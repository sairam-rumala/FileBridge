"""Ephemeral, opt-in browser receivers; existing download routes remain owners."""
import ipaddress
import secrets
import threading
import time

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from browser_share.tokens import new_token
from platform_windows.paths import resource

VISIBLE_SECONDS = 12


class JoinBody(BaseModel):
    name: str = Field(default="Phone or tablet", min_length=1, max_length=64)


class NearbyBrowsers:
    def __init__(self, server):
        self.server = server
        self.lock = threading.RLock()
        self.invitations = {}
        self.clients = {}
        server.app.get("/nearby/{ticket}")(self.page)
        server.app.post("/nearby/{ticket}/join")(self.join)
        server.app.post("/nearby-client/{ident}/poll")(self.poll)
        server.app.post("/nearby-client/{ident}/leave")(self.leave)

    def _cleanup(self):
        now = time.monotonic()
        self.invitations = {k: v for k, v in self.invitations.items() if v["expires"] > now}
        self.clients = {k: v for k, v in self.clients.items() if v["expires"] > now and now - v["seen"] < 60}

    def invite(self, address, network):
        self.server.require_running()
        address = str(ipaddress.IPv4Address(address))
        network = ipaddress.IPv4Network(network, strict=False)
        if ipaddress.IPv4Address(address) not in network:
            raise ValueError("Adapter IP must belong to its network")
        with self.lock:
            self._cleanup()
            if len(self.invitations) >= 8:
                raise RuntimeError("Close an existing phone connection window first")
            ticket = new_token()
            self.invitations[ticket] = dict(address=address, network=network,
                                            expires=time.monotonic() + 900, client=None)
            return ticket

    def revoke_invite(self, ticket):
        with self.lock:
            self.invitations.pop(ticket, None)

    def _invitation(self, ticket, request):
        self._cleanup()
        invitation = self.invitations.get(ticket)
        if invitation is None:
            raise HTTPException(410, "Connection code expired. Ask for a new QR code.")
        try:
            remote = ipaddress.IPv4Address(request.client.host)
        except (ValueError, AttributeError):
            raise HTTPException(403, "Join from the selected local network")
        if request.url.hostname != invitation["address"] or remote not in invitation["network"]:
            raise HTTPException(403, "Join from the selected local network")
        return invitation

    def page(self, ticket: str, request: Request):
        with self.lock:
            self._invitation(ticket, request)
        return HTMLResponse(resource("browser_share/templates/nearby.html").read_text(encoding="utf-8"),
                            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
                                     "X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff"})

    def join(self, ticket: str, request: Request, body: JoinBody):
        with self.lock:
            invitation = self._invitation(ticket, request)
            if invitation["client"]:
                raise HTTPException(409, "This QR code has already connected a device. Request a new one.")
            if len(self.clients) >= 32:
                raise HTTPException(429, "Too many connected browsers")
            ident, key = new_token(), new_token()
            name = " ".join(body.name.split())[:64] or "Phone or tablet"
            now = time.monotonic()
            self.clients[ident] = dict(key=key, name=name, ip=request.client.host,
                                      source_ip=invitation["address"], seen=now,
                                      expires=now + 900, offer=None, busy=False)
            invitation["client"] = ident
        return {"id": ident, "key": key}

    def poll(self, ident: str, request: Request):
        with self.lock:
            self._cleanup()
            client = self.clients.get(ident)
            key = request.headers.get("authorization", "").removeprefix("Bearer ")
            if not client or not secrets.compare_digest(key, client["key"]):
                raise HTTPException(401, "Connection expired. Scan a new QR code.")
            if request.client.host != client["ip"] or request.url.hostname != client["source_ip"]:
                raise HTTPException(403, "Network changed. Reconnect with a new QR code.")
            client["seen"] = time.monotonic()
            offer = client["offer"]
            if offer:
                with self.server.lock:
                    try:
                        self.server._get(offer["token"])
                    except HTTPException:
                        client["offer"] = offer = None
            return {"offer": offer, "busy": client["busy"]}

    def snapshot(self):
        if not self.server.is_running():
            return []
        with self.lock:
            self._cleanup()
            return [dict(name=c["name"], device_id="browser:" + ident, browser_id=ident,
                         ip=c["ip"], port=self.server.port, receiver_kind="browser",
                         bound_source=c["source_ip"])
                    for ident, c in self.clients.items() if time.monotonic() - c["seen"] < VISIBLE_SECONDS]

    def leave(self, ident: str, request: Request):
        with self.lock:
            client = self.clients.get(ident)
            key = request.headers.get('authorization', '').removeprefix('Bearer ')
            if not client or not secrets.compare_digest(key, client['key']):
                raise HTTPException(401, 'Connection expired')
            if request.client.host != client['ip'] or request.url.hostname != client['source_ip']:
                raise HTTPException(403, 'Network changed')
            self.clients.pop(ident, None)
        return {'left': True}

    def deliver(self, ident, source_ip, paths, folder_name=None):
        with self.lock:
            self._cleanup()
            client = self.clients.get(ident)
            if not client or time.monotonic() - client["seen"] >= VISIBLE_SECONDS or client["source_ip"] != source_ip:
                raise RuntimeError("Phone disconnected or network changed. Connect it again.")
            if client["busy"] or client["offer"]:
                raise RuntimeError("This device already has a file offer. Wait for it to finish or expire.")
            client["busy"] = True
        token = None
        try:
            token = self.server.create(paths, **({"folder_name": folder_name} if folder_name else {}))
            with self.lock:
                self._cleanup()
                if self.clients.get(ident) is not client:
                    raise RuntimeError("Phone disconnected while preparing files. Reconnect and retry.")
                client["offer"] = dict(token=token, url="/share/" + token,
                                       download="/share/" + token + "/download")
            return token
        except Exception:
            if token:
                self.server.stop(token)
            raise
        finally:
            with self.lock:
                client["busy"] = False

    def acknowledge_download(self, token):
        with self.lock:
            matched = False
            for client in self.clients.values():
                if client["offer"] and client["offer"]["token"] == token:
                    client["offer"] = None
                    matched = True
            return matched


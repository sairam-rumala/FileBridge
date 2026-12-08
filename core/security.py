"""TLS plus signed mutual challenge authentication and pinned certificates.

Private keys use Windows DPAPI at rest. Pair fingerprints out of band.
"""

import base64
import hashlib
import os
import ssl
import tempfile
from datetime import datetime, timedelta, timezone
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519
from cryptography.x509.oid import NameOID
from core.protocol import send, receive


def protect(data, decrypt=False):
    if os.name != "nt":
        return data
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_byte))]

    buffer = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_byte)))
    target = Blob()
    function = (
        ctypes.windll.crypt32.CryptUnprotectData
        if decrypt
        else ctypes.windll.crypt32.CryptProtectData
    )
    if not function(
        ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)
    ):
        raise OSError("Windows DPAPI failed")
    try:
        return ctypes.string_at(target.data, target.size)
    finally:
        ctypes.windll.kernel32.LocalFree(target.data)


class Identity:
    def __init__(self, root, device_id):
        folder = root / "identity"
        folder.mkdir(parents=True, exist_ok=True)
        keypath, certpath = folder / "key.bin", folder / "certificate.pem"
        if keypath.exists() and certpath.exists():
            self.key = serialization.load_pem_private_key(
                protect(keypath.read_bytes(), True), None
            )
            self.cert = x509.load_pem_x509_certificate(certpath.read_bytes())
        else:
            self.key = ed25519.Ed25519PrivateKey.generate()
            name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, device_id)])
            now = datetime.now(timezone.utc)
            self.cert = (
                x509.CertificateBuilder()
                .subject_name(name)
                .issuer_name(name)
                .public_key(self.key.public_key())
                .serial_number(x509.random_serial_number())
                .not_valid_before(now - timedelta(minutes=1))
                .not_valid_after(now + timedelta(days=3650))
                .sign(self.key, None)
            )
            keypath.write_bytes(protect(self.pem_key()))
            keypath.chmod(0o600)
            certpath.write_bytes(self.cert.public_bytes(serialization.Encoding.PEM))
        self.der = self.cert.public_bytes(serialization.Encoding.DER)
        self.fingerprint = hashlib.sha256(self.der).hexdigest()
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.minimum_version = ssl.TLSVersion.TLSv1_2
        # SSL requires a PEM filename. Temporary key is removed immediately after loading.
        fd, filename = tempfile.mkstemp(dir=folder)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(self.pem_key())
            self.context.load_cert_chain(certpath, filename)
        finally:
            os.unlink(filename)

    def pem_key(self):
        return self.key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )

    def handshake(self, sock, settings, devices, confirm, client=False):
        nonce = os.urandom(32).hex()
        send(
            sock,
            "HELLO",
            device_id=settings["device_id"],
            name=settings["name"],
            cert=base64.b64encode(self.der).decode(),
            nonce=nonce,
        )
        peer = receive(sock, {"HELLO"})
        certificate = x509.load_der_x509_certificate(
            base64.b64decode(peer["cert"], validate=True)
        )
        der = certificate.public_bytes(serialization.Encoding.DER)
        if client and der != sock.getpeercert(binary_form=True):
            raise ValueError("TLS certificate mismatch")
        if (
            len(peer["nonce"]) != 64
            or len(peer["device_id"]) > 100
            or len(peer["name"]) > 200
        ):
            raise ValueError("Invalid identity")
        # Bind both nonces and certificates to this TLS session's challenge.
        challenge = bytes.fromhex(peer["nonce"]) + self.der
        send(
            sock, "AUTH", signature=base64.b64encode(self.key.sign(challenge)).decode()
        )
        auth = receive(sock, {"AUTH"})
        certificate.public_key().verify(
            base64.b64decode(auth["signature"]), bytes.fromhex(nonce) + der
        )
        fingerprint = hashlib.sha256(der).hexdigest()
        devices.verify(
            peer["device_id"],
            fingerprint,
            lambda ident, fp: confirm(peer["name"], ident, fp),
        )
        return peer


def client_context():
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = (
        ssl.CERT_NONE
    )  # Explicit signed-challenge + certificate pinning follows before OFFER.
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    return context

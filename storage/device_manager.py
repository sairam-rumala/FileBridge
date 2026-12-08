"""Persist explicit certificate trust; never trust discovery identity alone."""

import hmac
from storage.json_storage import JsonStore


class DeviceManager(JsonStore):
    def __init__(self, root):
        super().__init__(
            root / "data/trusted_devices.json",
            {},
            lambda x: isinstance(x, dict)
            and all(
                isinstance(k, str) and isinstance(v, str) and len(v) == 64
                for k, v in x.items()
            ),
        )

    def verify(self, device_id, fingerprint, confirm):
        known = self.read().get(device_id)
        if known:
            if not hmac.compare_digest(known, fingerprint):
                raise ValueError("Peer certificate changed. Connection blocked.")
            return
        if not confirm(device_id, fingerprint):
            raise PermissionError("Pairing declined")
        self.update(lambda rows: rows.update({device_id: fingerprint}))

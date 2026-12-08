"""Persist user preferences and stable identity."""

import socket
import uuid
from pathlib import Path
from storage.json_storage import JsonStore


class SettingsManager(JsonStore):
    def __init__(self, root):
        defaults = dict(
            name=socket.gethostname(),
            device_id=str(uuid.uuid4()),
            download=str(Path.home() / "Downloads" / "LANShare"),
        )
        super().__init__(
            root / "data/settings.json",
            defaults,
            lambda x: isinstance(x, dict)
            and all(isinstance(x.get(k), str) and x[k] for k in defaults),
        )

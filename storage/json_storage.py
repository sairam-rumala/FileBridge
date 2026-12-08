"""Thread-safe, validated, atomic JSON storage with backup recovery."""

import copy
import json
import logging
import os
import threading
from pathlib import Path

_LOCK = threading.RLock()
_FILE_LOCKS = {}


class JsonStore:
    def __init__(self, path, default, validate):
        self.path = Path(path)
        with _LOCK:
            key = os.path.normcase(str(self.path.resolve()))
            self._lock = _FILE_LOCKS.setdefault(key, threading.RLock())
        self.default = default
        self.validate = validate
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.read()

    def read(self):
        with self._lock:
            for path in (self.path, self.path.with_suffix(".bak")):
                try:
                    value = json.loads(path.read_text())
                    if not self.validate(value):
                        raise ValueError("Invalid storage schema")
                    if path != self.path:
                        self._write(value)
                    return value
                except FileNotFoundError:
                    continue
                except (ValueError, OSError):
                    logging.warning("Recovering invalid storage: %s", path.name)
            value = copy.deepcopy(self.default)
            self._write(value)
            return value

    def _write(self, value):
        if not self.validate(value):
            raise ValueError("Invalid storage schema")
        temporary = self.path.with_suffix(".tmp")
        with temporary.open("w", encoding="utf-8") as stream:
            json.dump(value, stream, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, self.path)

    def update(self, operation):
        with self._lock:
            value = self.read()
            result = operation(value)
            if result is not None:
                value = result
            if not self.validate(value):
                raise ValueError("Invalid storage schema")
            backup = self.path.with_suffix(".bak")
            backup.write_bytes(self.path.read_bytes())
            self._write(value)
            return copy.deepcopy(value)

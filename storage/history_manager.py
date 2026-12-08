"""Bounded transfer history."""

from datetime import datetime, timezone
from storage.json_storage import JsonStore


class HistoryManager(JsonStore):
    def __init__(self, root):
        super().__init__(
            root / "data/transfer_history.json",
            [],
            lambda x: isinstance(x, list) and all(isinstance(i, dict) for i in x),
        )

    def record(self, **entry):
        entry["date"] = datetime.now(timezone.utc).isoformat()
        self.update(lambda rows: (rows + [entry])[-1000:])

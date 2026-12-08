"""Reserved metadata schema. Resume is explicitly deferred in V1."""

from storage.json_storage import JsonStore


class ResumeManager(JsonStore):
    def __init__(self, root):
        super().__init__(
            root / "data/resume_state.json", {}, lambda x: isinstance(x, dict)
        )

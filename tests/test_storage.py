from concurrent.futures import ThreadPoolExecutor
from storage.json_storage import JsonStore
from storage.settings_manager import SettingsManager
from storage.history_manager import HistoryManager


def test_concurrent(tmp_path):
    store = JsonStore(tmp_path / "x.json", {"n": 0}, lambda x: isinstance(x, dict))

    def increment(_):
        store.update(lambda x: x.update(n=x["n"] + 1))

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(increment, range(100)))
    assert store.read()["n"] == 100


def test_recovery(tmp_path):
    store = JsonStore(tmp_path / "x.json", [], lambda x: isinstance(x, list))
    store.update(lambda x: x + [1])
    store.update(lambda x: x + [2])
    store.path.write_text("{bad")
    assert store.read() == [1]


def test_identity_stable(tmp_path):
    assert (
        SettingsManager(tmp_path).read()["device_id"]
        == SettingsManager(tmp_path).read()["device_id"]
    )


def test_history_limit(tmp_path):
    history = HistoryManager(tmp_path)
    history.update(lambda x: [{}] * 1000)
    history.record(status="ok")
    assert len(history.read()) == 1000

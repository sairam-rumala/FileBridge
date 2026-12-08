from core.peer_manager import PeerManager


def test_duplicate_and_removal():
    manager = PeerManager()
    manager.update("x", {"name": "old"})
    manager.update("x", {"name": "new"})
    assert manager.snapshot() == [{"name": "new"}]
    manager.remove("x")
    assert manager.snapshot() == []

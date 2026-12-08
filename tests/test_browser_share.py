import io
import zipfile
from fastapi.testclient import TestClient
from browser_share.server import BrowserServer
from platform_windows.paths import resource
from storage.history_manager import HistoryManager


def test_download_and_stop(tmp_path):
    path = tmp_path / "hello.txt"
    path.write_text("hello")
    server = BrowserServer(HistoryManager(tmp_path), port=0)
    client = TestClient(server.app)
    try:
        server.start()
        token = server.create([path])
        page = client.get("/share/" + token)
        assert page.status_code == 200
        assert f'src="/share/{token}/cat.gif"' in page.text
        image = client.get("/share/" + token + "/cat.gif")
        assert image.status_code == 200
        assert image.headers["content-type"] == "image/gif"
        assert image.content == resource("assets/Cool Cat Sticker.gif").read_bytes()
        response = client.get("/share/" + token + "/download")
        assert response.status_code == 200
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            assert archive.read("hello.txt") == b"hello"
        server.stop(token)
        assert client.get("/share/" + token).status_code == 410
        expired = server.create([path], ttl=-1)
        assert client.get("/share/" + expired).status_code == 410
        assert client.get("/share/" + expired + "/cat.gif").status_code == 410
        assert client.get("/share/invalid/download").status_code == 410
    finally:
        server.close()

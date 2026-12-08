import pytest
from core.manifests import safe_path, build


@pytest.mark.parametrize(
    "path",
    [
        "../x",
        "/etc/passwd",
        "C:/test",
        "x\\y",
        "CON.txt",
        "a/../b",
        "a//b",
        "a.",
        "a:stream",
        "a\x00",
    ],
)
def test_unsafe(path):
    with pytest.raises(ValueError):
        safe_path(path)


def test_nested():
    assert str(safe_path("folder/file.bin")) == "folder/file.bin"


def test_symlink(tmp_path):
    p = tmp_path / "x"
    p.write_bytes(b"x")
    q = tmp_path / "y"
    try:
        q.symlink_to(p)
    except OSError as error:
        if getattr(error, "winerror", None) == 1314:
            pytest.skip("Windows account lacks the symlink-creation privilege")
        raise
    with pytest.raises(ValueError):
        build([q])

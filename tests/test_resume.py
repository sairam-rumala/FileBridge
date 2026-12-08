from storage.resume_manager import ResumeManager


def test_resume_explicitly_unused(tmp_path):
    assert ResumeManager(tmp_path).read() == {}

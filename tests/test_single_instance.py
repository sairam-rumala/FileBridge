"""Exercise real process locks and local activation on isolated runtime roots."""

import os
from pathlib import Path
import subprocess
import sys
import time

from PySide6.QtWidgets import QWidget

from app.single_instance import SingleInstance


PROBE = r'''
import sys
from pathlib import Path
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QWidget
from app.single_instance import SingleInstance

root, report, stop = map(Path, sys.argv[1:])
qt = QApplication([])
guard = SingleInstance(root)
try:
    if not guard.acquire_or_notify():
        report.write_text("duplicate")
        sys.exit(0)
    window = QWidget()
    window.showMinimized()
    guard.set_window(window)
    def activated():
        with report.open("a") as stream:
            stream.write("\nactivated:" + str(not window.isMinimized()))
    guard.activation_requested.connect(activated)
    report.write_text("owner")
    timer = QTimer()
    timer.timeout.connect(lambda: qt.quit() if stop.exists() else None)
    timer.start(20)
    QTimer.singleShot(20000, qt.quit)
    qt.exec()
finally:
    guard.close()
'''


def wait_until(condition, timeout=12):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.03)
    raise AssertionError("Timed out waiting for child process")


def launch(root, report, stop):
    environment = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    return subprocess.Popen(
        [sys.executable, "-c", PROBE, str(root), str(report), str(stop)],
        cwd=Path(__file__).resolve().parents[1], env=environment,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )


def finish(process):
    out, err = process.communicate(timeout=12)
    assert process.returncode == 0, (out.decode(errors="replace"), err.decode(errors="replace"))


def cleanup(processes):
    for process in processes:
        if process.poll() is None:
            process.kill()
        process.communicate(timeout=5)


def test_simultaneous_launches_have_one_owner_and_activate_it(tmp_path):
    root, stop = tmp_path / "runtime", tmp_path / "stop"
    reports = [tmp_path / f"launch-{i}" for i in range(8)]
    processes = [launch(root, report, stop) for report in reports]
    try:
        wait_until(lambda: all(report.exists() for report in reports))
        owners = [i for i, report in enumerate(reports) if report.read_text().startswith("owner")]
        assert len(owners) == 1
        owner = owners[0]
        for index, process in enumerate(processes):
            if index != owner:
                finish(process)
                assert reports[index].read_text() == "duplicate"
        wait_until(lambda: reports[owner].read_text().count("activated:True") == 7)
        assert processes[owner].poll() is None
        stop.touch()
        finish(processes[owner])
    finally:
        cleanup(processes)


def test_lock_releases_after_normal_exit_and_forced_termination(tmp_path):
    root = tmp_path / "runtime"
    processes = []
    try:
        for index in range(3):
            report, stop = tmp_path / f"report-{index}", tmp_path / f"stop-{index}"
            process = launch(root, report, stop)
            processes.append(process)
            wait_until(report.exists)
            assert report.read_text() == "owner"
            if index == 1:
                process.kill()
                process.communicate(timeout=5)
            else:
                stop.touch()
                finish(process)
    finally:
        cleanup(processes)


def test_activation_before_window_is_ready_is_retained(qapp, tmp_path):
    guard = SingleInstance(tmp_path)
    window = QWidget()
    try:
        assert guard.acquire_or_notify()
        guard.activation_requested.emit()
        assert guard.pending_activation
        window.showMinimized()
        guard.set_window(window)
        assert not guard.pending_activation
        assert not window.isMinimized()
        assert window.isVisible()
    finally:
        window.close()
        guard.close()


def test_entrypoint_duplicates_do_not_create_services(tmp_path):
    # Run the real main() and Qt event loop, substituting only the heavyweight
    # services/window so this regression does not bind LAN ports or user data.
    script = r'''
import os, sys, types
from pathlib import Path
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QWidget
root = Path(sys.argv[1])
os.environ["LOCALAPPDATA"] = str(root)
services = types.ModuleType("app.lifecycle")
class Application:
    def __init__(self):
        with (root / "services").open("a") as stream:
            stream.write("started\n")
services.Application = Application
sys.modules["app.lifecycle"] = services
ui = types.ModuleType("ui.main_window")
class MainWindow(QWidget):
    def __init__(self, services):
        super().__init__()
        self.timer = QTimer(self)
        self.timer.timeout.connect(lambda: QApplication.quit() if (root / "stop").exists() else None)
        self.timer.start(20)
        QTimer.singleShot(20000, QApplication.quit)
ui.MainWindow = MainWindow
sys.modules["ui.main_window"] = ui
from main import main
sys.exit(main())
'''
    environment = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    processes = []
    try:
        def start():
            process = subprocess.Popen(
                [sys.executable, "-c", script, str(tmp_path)],
                cwd=Path(__file__).resolve().parents[1], env=environment,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            )
            processes.append(process)
            return process
        owner = start()
        wait_until(lambda: (tmp_path / "services").exists())
        duplicates = [start() for _ in range(5)]
        for duplicate in duplicates:
            finish(duplicate)
        assert owner.poll() is None
        assert (tmp_path / "services").read_text().splitlines() == ["started"]
        (tmp_path / "stop").touch()
        finish(owner)
    finally:
        cleanup(processes)

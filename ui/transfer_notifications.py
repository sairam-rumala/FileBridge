"""Receive-completion dialogs and verified file relocation."""

import shutil
import tempfile
import threading
import uuid
from pathlib import Path

from PySide6.QtCore import (
    QObject,
    Signal,
    Slot,
    Qt,
    QUrl,
)
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from core.integrity import sha256
from ui.components import size_text


def _snapshot(folder):
    """Record directory contents and file hashes."""
    rows = {}

    for path in sorted(folder.rglob("*")):
        if path.is_symlink():
            raise ValueError(
                "A symbolic link was found. "
                "The received folder was not moved."
            )

        key = path.relative_to(folder).as_posix()

        if path.is_dir():
            rows[key] = None

        elif path.is_file():
            rows[key] = (
                path.stat().st_size,
                sha256(path),
            )

        else:
            raise ValueError(
                "Unsupported entry in the received folder."
            )

    return rows


def move_received_folder(source, destination):
    """Copy and verify before removing the original."""
    source = Path(source)
    destination = Path(destination)

    if source.is_symlink() or not source.is_dir():
        raise ValueError(
            "The received folder is no longer available."
        )

    source = source.resolve()
    destination = destination.resolve()

    if not destination.is_dir():
        raise ValueError(
            "Choose an existing destination folder."
        )

    if (
        destination == source
        or destination.is_relative_to(source)
    ):
        raise ValueError(
            "Choose a location outside the received folder."
        )

    if source.parent == destination:
        return (
            str(source),
            "The files are already in this location.",
        )

    original = _snapshot(source)

    stage = Path(
        tempfile.mkdtemp(
            prefix=".lanshare-moving-",
            dir=destination,
        )
    )

    try:
        shutil.copytree(
            source,
            stage,
            dirs_exist_ok=True,
            symlinks=True,
        )

        if (
            _snapshot(stage) != original
            or _snapshot(source) != original
        ):
            raise OSError(
                "Verification failed or files changed during "
                "the move. The original folder was kept."
            )

        target = destination / source.name

        if target.exists():
            target = destination / (
                f"{source.name}-{uuid.uuid4().hex[:8]}"
            )

        # Windows refuses to rename over an existing destination.
        stage.rename(target)

        try:
            shutil.rmtree(source)
            warning = ""
        except OSError:
            warning = (
                "The files are safe in the new folder, but some "
                "files in the original folder could not be removed."
            )

        return str(target), warning

    finally:
        if stage.exists():
            shutil.rmtree(
                stage,
                ignore_errors=True,
            )


class ReceivedDialog(QDialog):
    saveRequested = Signal(str)

    def __init__(self, state, parent):
        super().__init__(parent)

        self.setWindowTitle("Files received")
        self.setMinimumWidth(460)
        self.setAttribute(Qt.WA_DeleteOnClose)

        self.path = state["saved_path"]
        self.busy = False

        layout = QVBoxLayout(self)

        heading = QLabel(
            "Files received successfully"
        )
        heading.setStyleSheet(
            "font-size: 20px;"
            "font-weight: 700;"
            "color: #185753;"
        )
        layout.addWidget(heading)

        summary = QLabel(
            f"From: {state['peer']}\n"
            f"{len(state.get('files', []))} file(s) · "
            f"{size_text(state.get('total', 0))}"
        )
        summary.setTextFormat(Qt.PlainText)
        layout.addWidget(summary)

        self.location = QLabel()
        self.location.setTextFormat(Qt.PlainText)
        self.location.setWordWrap(True)
        self.location.setTextInteractionFlags(
            Qt.TextSelectableByMouse
        )
        layout.addWidget(self.location)

        self.status = QLabel("")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        actions = QHBoxLayout()

        self.open_button = QPushButton(
            "Open folder"
        )
        self.save_button = QPushButton(
            "Save elsewhere…"
        )
        self.done_button = QPushButton(
            "Done"
        )

        for button in (
            self.open_button,
            self.save_button,
            self.done_button,
        ):
            actions.addWidget(button)

        layout.addLayout(actions)

        self.open_button.clicked.connect(
            self.open_folder
        )
        self.save_button.clicked.connect(
            self.choose_folder
        )
        self.done_button.clicked.connect(
            self.close
        )

        self.set_path(self.path)

    def set_path(self, path):
        self.path = path
        self.location.setText(
            f"Saved to:\n{path}"
        )

    def set_busy(self, busy):
        self.busy = busy

        for button in (
            self.open_button,
            self.save_button,
            self.done_button,
        ):
            button.setEnabled(not busy)

        self.status.setText(
            "Moving and verifying files… Please wait."
            if busy
            else ""
        )

    def open_folder(self):
        opened = QDesktopServices.openUrl(
            QUrl.fromLocalFile(self.path)
        )

        if not opened:
            QMessageBox.warning(
                self,
                "Open folder",
                f"Could not open:\n{self.path}",
            )

    def choose_folder(self):
        destination = QFileDialog.getExistingDirectory(
            self,
            "Choose where to save received files",
            str(Path(self.path).parent),
        )

        if destination:
            self.saveRequested.emit(destination)

    def reject(self):
        if not self.busy:
            super().reject()

    def closeEvent(self, event):
        if self.busy:
            event.ignore()
        else:
            event.accept()


class TransferNotifications(QObject):
    moveFinished = Signal(object)
    pathChanged = Signal(str, str)

    def __init__(self, parent, history):
        super().__init__(parent)

        self.window = parent
        self.history = history
        self.seen = set()
        self.dialogs = {}

        self.moveFinished.connect(
            self._move_finished
        )

    @Slot(object)
    def update_transfer(self, state):
        if (
            state.get("direction") != "received"
            or state.get("status") != "Completed"
            or not state.get("saved_path")
        ):
            return

        ident = state["id"]

        if ident in self.seen:
            return

        self.seen.add(ident)

        self.show_received(state)

    @Slot(object, bool)
    def show_received(self, state, choose_destination=False):
        """Reopen completed receipts without replaying automatic notifications."""
        if not state.get("saved_path"):
            return
        ident = state["id"]
        dialog = self.dialogs.get(ident)
        if dialog is not None:
            dialog.show()
            dialog.raise_()
            if choose_destination and not dialog.busy:
                dialog.choose_folder()
            return

        dialog = ReceivedDialog(
            state,
            self.window,
        )
        self.dialogs[ident] = dialog

        dialog.saveRequested.connect(
            lambda destination, key=ident: self._move(
                key,
                destination,
            )
        )

        dialog.destroyed.connect(
            lambda *_, key=ident: self.dialogs.pop(
                key,
                None,
            )
        )

        dialog.show()
        dialog.raise_()
        if choose_destination:
            dialog.choose_folder()

    def _move(self, ident, destination):
        dialog = self.dialogs.get(ident)

        if not dialog or dialog.busy:
            return

        source = dialog.path
        dialog.set_busy(True)

        def work():
            result = {"id": ident}

            try:
                path, warning = move_received_folder(
                    source,
                    destination,
                )

                result.update(
                    path=path,
                    warning=warning,
                )

                try:
                    self.history.update(
                        lambda rows: [
                            dict(row, saved_path=path)
                            if row.get("id") == ident
                            else row
                            for row in rows
                        ]
                    )
                except Exception:
                    result["warning"] = (
                        warning
                        + "\nFiles were saved, but the history "
                        "location could not be updated."
                    ).strip()

            except Exception as error:
                result["error"] = str(error)

            try:
                self.moveFinished.emit(result)
            except RuntimeError:
                pass

        threading.Thread(
            target=work,
            daemon=True,
        ).start()

    @Slot(object)
    def _move_finished(self, result):
        if "path" in result:
            self.pathChanged.emit(result["id"], result["path"])

        dialog = self.dialogs.get(result["id"])

        if not dialog:
            return

        dialog.set_busy(False)

        if "error" in result:
            QMessageBox.warning(
                dialog,
                "Could not move files",
                result["error"],
            )
            return

        dialog.set_path(result["path"])
        dialog.status.setText(
            result.get("warning")
            or "Files saved in the new location."
        )
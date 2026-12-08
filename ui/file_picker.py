"""File picker with a folder illustration and readable file rows."""

from pathlib import Path

from PySide6.QtCore import QByteArray, QEvent, QSize, Qt
from PySide6.QtSvgWidgets import QSvgWidget
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ui.components import button, label, size_text
from platform_windows.folder_picker import select_folders
from core.manifests import folder_name as validate_folder_name


FOLDER_SVG = b"""
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 240 200">
 <defs>
  <linearGradient id="folder" x1="0" y1="0" x2="0" y2="1">
   <stop stop-color="#FFE47A"/>
   <stop offset="1" stop-color="#FFD23F"/>
  </linearGradient>
 </defs>

 <circle cx="120" cy="95" r="85" fill="#E8F6F5"/>
 <ellipse cx="120" cy="178" rx="82" ry="8" fill="#D6EBE7"/>

 <path
  d="M45 87Q45 80 53 80H91L105 95H187Q195 95 195 103V166H45Z"
  fill="#FFD23F" stroke="#E6B800" stroke-width="2"
 />

 <g transform="rotate(-12 100 100)">
  <rect x="64" y="50" width="82" height="104"
        rx="7" fill="#DAE7E4"/>
  <rect x="61" y="47" width="82" height="104"
        rx="7" fill="#FFFFFF"
        stroke="#D8E4E0" stroke-width="2"/>
  <path d="M76 74H125M76 88H125M76 102H113"
        stroke="#D9E5E2" stroke-width="5"
        stroke-linecap="round"/>
 </g>

 <g transform="rotate(12 151 100)">
  <rect x="116" y="61" width="68" height="94"
        rx="7" fill="#FFFFFF"
        stroke="#D8E4E0" stroke-width="2"/>
  <path d="M129 84H169M129 98H169M129 112H158"
        stroke="#D9E5E2" stroke-width="5"
        stroke-linecap="round"/>
 </g>

 <path d="M109 24H131V63H148L120 94L92 63H109Z"
       fill="#2BA8A2"/>

 <path
  d="M43 105H94L106 117H192L181 172Q180 180 171 180H57Q48 180 47 172Z"
  fill="url(#folder)" stroke="#E6B800" stroke-width="2"
 />
</svg>
"""


class ElidedLabel(QLabel):
    """Keep long filenames and paths inside the available row width."""

    def __init__(self, text, parent=None):
        super().__init__(parent)

        self.full_text = text
        self.setTextFormat(Qt.PlainText)
        self.setToolTip(text)
        self.setMinimumWidth(0)
        self.setSizePolicy(
            QSizePolicy.Ignored,
            QSizePolicy.Preferred,
        )
        self.setText(text)

    def resizeEvent(self, event):
        self.setText(
            self.fontMetrics().elidedText(
                self.full_text,
                Qt.ElideMiddle,
                max(0, self.contentsRect().width()),
            )
        )
        super().resizeEvent(event)


class FileRow(QWidget):
    def __init__(self, path, detail):
        super().__init__()

        # Let clicks select the underlying list item.
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(5)

        top = QHBoxLayout()
        top.setSpacing(20)

        name = ElidedLabel(Path(path).name or path)
        name.setStyleSheet(
            "color: #123F3D;"
            "font-size: 15px;"
            "font-weight: 700;"
        )

        size = QLabel(detail)
        size.setTextFormat(Qt.PlainText)
        size.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        size.setStyleSheet(
            "color: #123F3D;"
            "font-size: 14px;"
            "font-weight: 700;"
        )

        top.addWidget(name, 1)
        top.addWidget(size, 0)
        layout.addLayout(top)

        location = ElidedLabel(path)
        location.setStyleSheet(
            "color: #69817D;"
            "font-size: 12px;"
            "font-weight: 400;"
        )
        layout.addWidget(location)


class FilePicker(QWidget):
    def __init__(self):
        super().__init__()

        self.paths = []
        self._selection_versions = {}
        self._selection_version = 0
        self.setAcceptDrops(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.hint = label(
            "Drop files or folders here",
            "section",
        )
        self.hint.setAlignment(Qt.AlignCenter)
        self.hint.setMinimumHeight(64)
        layout.addWidget(self.hint)

        self.count = label("No files selected", "muted")
        layout.addWidget(self.count)

        self.folder_name = QLineEdit()
        self.folder_name.setMaxLength(100)
        self.folder_name.setPlaceholderText("Received folder name (optional)")
        self.folder_name.setAccessibleName("Received folder name (optional)")
        layout.addWidget(self.folder_name)

        self.list = QListWidget()
        self.list.setObjectName("filePickerList")
        self.list.setMinimumHeight(100)
        self.list.setAcceptDrops(False)
        self.list.setHorizontalScrollBarPolicy(
            Qt.ScrollBarAlwaysOff
        )
        self.list.setStyleSheet("""
            QListWidget#filePickerList::item {
                padding: 0px;
                margin: 4px 2px;
                border-left: 3px solid #3CC4BD;
                border-radius: 10px;
            }

            QListWidget#filePickerList::item:selected {
                background: #FFF0AD;
            }

            QListWidget#filePickerList::item:hover {
                background: #E8F6F5;
            }
        """)
        layout.addWidget(self.list, 1)

        # Empty-state illustration lives inside the file-list area.
        self.empty = QWidget(self.list.viewport())
        self.empty.setAttribute(
            Qt.WA_TransparentForMouseEvents
        )

        empty_layout = QVBoxLayout(self.empty)
        empty_layout.setContentsMargins(10, 10, 10, 10)
        empty_layout.setSpacing(7)
        empty_layout.addStretch()

        self.art = QSvgWidget()
        self.art.load(QByteArray(FOLDER_SVG))
        empty_layout.addWidget(
            self.art,
            0,
            Qt.AlignCenter,
        )

        self.empty_title = label("Drop your files here")
        self.empty_title.setAlignment(Qt.AlignCenter)
        self.empty_title.setStyleSheet(
            "color: #185753;"
            "font-size: 18px;"
            "font-weight: 700;"
        )
        empty_layout.addWidget(self.empty_title)

        self.empty_help = label(
            "or use Add files or Add folders below",
            "muted",
        )
        self.empty_help.setAlignment(Qt.AlignCenter)
        empty_layout.addWidget(self.empty_help)
        empty_layout.addStretch()

        self.list.viewport().installEventFilter(self)

        actions = QHBoxLayout()

        for title, action in [
            ("Add files", self.files),
            ("Add folders", self.folder),
            ("Remove", self.remove),
            ("Clear", self.clear),
        ]:
            actions.addWidget(button(title, action))

        layout.addLayout(actions)
        self._position_empty()

    def _position_empty(self):
        rect = self.list.viewport().rect()
        self.empty.setGeometry(rect)

        height = min(
            160,
            max(28, rect.height() - 115),
        )
        self.art.setFixedSize(
            round(height * 1.2),
            height,
        )

        self.empty_title.setVisible(rect.height() >= 95)
        self.empty_help.setVisible(rect.height() >= 140)
        self.empty.setVisible(not self.paths)
        self.empty.raise_()

    def eventFilter(self, watched, event):
        if (
            watched is self.list.viewport()
            and event.type() == QEvent.Resize
        ):
            self._position_empty()

        return super().eventFilter(watched, event)

    def render(self):
        selected = self.list.currentItem()
        selected_path = (
            selected.data(Qt.UserRole)
            if selected
            else None
        )

        self.list.clear()

        for path in self.paths:
            source = Path(path)

            try:
                info = source.stat()
                detail = (
                    "Folder"
                    if source.is_dir()
                    else size_text(info.st_size)
                )
            except OSError:
                detail = "Unavailable"

            item = QListWidgetItem()
            item.setData(Qt.UserRole, path)
            item.setData(
                Qt.AccessibleTextRole,
                f"{source.name}, {detail}, {path}",
            )
            item.setToolTip(path)
            item.setSizeHint(QSize(0, 76))

            self.list.addItem(item)
            self.list.setItemWidget(
                item,
                FileRow(path, detail),
            )

            if path == selected_path:
                self.list.setCurrentItem(item)

        self.count.setText(
            f"{len(self.paths)} item(s) selected"
            if self.paths
            else "No files selected"
        )
        self._position_empty()

    def add(self, paths):
        for path in paths:
            # Keep every chosen root, even if it becomes unavailable after the
            # dialog closes. Strict preparation must report it, never omit it.
            if path not in self.paths:
                self.paths.append(path)
                self._selection_version += 1
                self._selection_versions[path] = self._selection_version

        self.render()

    def files(self):
        paths = QFileDialog.getOpenFileNames(
            self,
            "Select files",
        )[0]
        self.add(paths)

    def destination_name(self):
        try:
            return validate_folder_name(self.folder_name.text())
        except ValueError:
            self.folder_name.setFocus()
            raise

    def folder(self):
        try:
            paths = select_folders(owner=int(self.window().winId()))
        except OSError as error:
            QMessageBox.warning(self, "Select folders", str(error))
            return
        self.add(paths)

    def remove(self):
        index = self.list.currentRow()

        if index >= 0:
            path = self.paths.pop(index)
            self._selection_versions.pop(path, None)
            self.render()

    def clear(self):
        self.paths.clear()
        self._selection_versions.clear()
        self.render()

    def snapshot_selection(self):
        """Identify the selections submitted, including later re-selection."""
        self._selection_versions = {path: version for path, version in self._selection_versions.items()
                                    if path in self.paths}
        for path in self.paths:
            if path not in self._selection_versions:
                self._selection_version += 1
                self._selection_versions[path] = self._selection_version
        return {path: self._selection_versions[path] for path in self.paths}

    def discard_sent(self, selection):
        """Remove only the successfully sent selections; never delete files."""
        sent = {path for path, version in selection.items()
                if self._selection_versions.get(path) == version}
        if not sent:
            return
        self.paths[:] = [path for path in self.paths if path not in sent]
        for path in sent:
            self._selection_versions.pop(path, None)
        self.render()

    def dragEnterEvent(self, event):
        if any(
            url.isLocalFile()
            for url in event.mimeData().urls()
        ):
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        if any(
            url.isLocalFile()
            for url in event.mimeData().urls()
        ):
            event.acceptProposedAction()

    def dropEvent(self, event):
        self.add([
            url.toLocalFile()
            for url in event.mimeData().urls()
            if url.isLocalFile()
        ])
        event.acceptProposedAction()

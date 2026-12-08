"""LANShare desktop entry point."""

import sys
from PySide6.QtWidgets import QApplication, QMessageBox
from PySide6.QtGui import QIcon
from app.single_instance import SingleInstance
from platform_windows.paths import resource, runtime_root


def main():
    qt = QApplication(sys.argv)
    qt.setApplicationName("FileBridge")
    instance = SingleInstance(runtime_root())
    try:
        try:
            if not instance.acquire_or_notify():
                return 0
        except RuntimeError as error:
            QMessageBox.warning(None, "FileBridge", str(error))
            return 1

        # Duplicate launches exit before loading or creating application services.
        from app.lifecycle import Application
        from ui.main_window import MainWindow

        qt.setWindowIcon(QIcon(str(resource("assets/app.ico"))))
        qt.setStyleSheet(resource("assets/styles.qss").read_text())
        services = Application()
        window = MainWindow(services)
        window.show()
        instance.set_window(window)
        return qt.exec()
    finally:
        instance.close()


if __name__ == "__main__":
    sys.exit(main())

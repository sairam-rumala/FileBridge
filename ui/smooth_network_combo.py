"""Network selector with an integrated arrow and stable popup."""

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QPointF,
    QPropertyAnimation,
    Qt,
)
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QApplication,
    QAbstractItemView,
    QComboBox,
    QGraphicsOpacityEffect,
)


class SmoothNetworkCombo(QComboBox):
    def __init__(self, parent=None):
        super().__init__(parent)

        # Prevent Qt's default animation competing with this one.
        QApplication.setEffectEnabled(
            Qt.UI_AnimateCombo,
            False,
        )

        self.setMaxVisibleItems(6)
        self.view().setVerticalScrollMode(
            QAbstractItemView.ScrollPerPixel
        )

        self.setStyleSheet("""
            QComboBox {
                background: #FFF8E7;
                color: #185753;
                border: 1px solid #DACFAE;
                border-radius: 10px;
                padding: 10px 36px 10px 12px;
                min-height: 22px;
            }

            QComboBox:hover {
                border-color: #2BA8A2;
            }

            QComboBox:focus {
                border-color: #1E8C86;
            }

            QComboBox:disabled {
                color: #879C99;
            }

            QComboBox::drop-down {
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 30px;
                border: none;
                background: transparent;
            }

            QComboBox::down-arrow {
                image: none;
                width: 0px;
                height: 0px;
            }

            QComboBox QAbstractItemView {
                background: #FFFFFF;
                color: #185753;
                border: 1px solid #A4DCD6;
                border-radius: 8px;
                padding: 4px;
                outline: 0px;
                selection-background-color: #E8F6F5;
                selection-color: #185753;
            }

            QComboBox QAbstractItemView::item {
                min-height: 32px;
                padding: 6px 10px;
            }
        """)

        # Animate the list contents, not the popup's position
        # or operating-system window opacity.
        viewport = self.view().viewport()

        self._fade = QGraphicsOpacityEffect(viewport)
        self._fade.setOpacity(1.0)
        viewport.setGraphicsEffect(self._fade)

        self._animation = QPropertyAnimation(
            self._fade,
            b"opacity",
            self,
        )
        self._animation.setDuration(140)
        self._animation.setStartValue(0.35)
        self._animation.setEndValue(1.0)
        self._animation.setEasingCurve(
            QEasingCurve.OutCubic
        )

        self.view().installEventFilter(self)

    def paintEvent(self, event):
        super().paintEvent(event)

        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        color = QColor(
            "#1E8C86" if self.isEnabled() else "#879C99"
        )
        painter.setPen(
            QPen(
                color,
                2,
                Qt.SolidLine,
                Qt.RoundCap,
                Qt.RoundJoin,
            )
        )

        x = self.width() - 18
        y = self.height() / 2
        direction = -1 if self.view().isVisible() else 1

        painter.drawPolyline(
            QPolygonF([
                QPointF(x - 4, y - 2 * direction),
                QPointF(x, y + 2 * direction),
                QPointF(x + 4, y - 2 * direction),
            ])
        )
        painter.end()

    def showPopup(self):
        self._animation.stop()
        self._fade.setOpacity(0.35)

        super().showPopup()

        if self.view().isVisible():
            self._animation.start()
        else:
            self._fade.setOpacity(1.0)

        self.update()

    def hidePopup(self):
        self._animation.stop()
        super().hidePopup()

        self._fade.setOpacity(1.0)
        self.update()

    def eventFilter(self, watched, event):
        # Also reset when clicking outside or pressing Escape.
        if (
            watched is self.view()
            and event.type() == QEvent.Hide
        ):
            self._animation.stop()
            self._fade.setOpacity(1.0)
            self.update()

        return super().eventFilter(watched, event)
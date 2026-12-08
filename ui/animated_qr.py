"""Native blue-tree-to-QR animation; no browser engine or Pillow required."""

import math
from PySide6.QtCore import Property, QEasingCurve, QPointF, QRectF, QSize, QVariantAnimation, Signal, QElapsedTimer, QTimer
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget


LEAVES = ('#2465A0', '#387CB4', '#5393C0', '#79ADD0')
QR_LEAVES = ('#245C8A', '#306B9A', '#1E537D', '#396C93')
STEM = '#704C32'


def _random(index, salt=1):
    value = math.sin(index * 127.1 + salt * 311.7) * 43758.5453
    return value - math.floor(value)


class AnimatedQR(QWidget):
    """A fixed blue tree that reveals only the URL supplied by the app."""

    viewChanged = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(180, 230)
        self.setAccessibleName('Blue tree. Create a share, then click Click here to reveal its QR code.')
        self._url = None
        self._matrix = []
        self._n = 0
        self._progress = 0.0
        self._target = 0.0
        self._particles = []
        self._layout = []
        self._tree = QImage()
        self._qr = QImage()
        self._side = self._left = self._top = self._cell = 0
        self._colors = self._make_colors()
        self._leaf_colors = [QColor(color) for color in LEAVES]
        self._wind_time = 0.0
        self._wind_layout = []
        self._clock = QElapsedTimer()
        self._clock.start()
        self._last_tick = 0
        self._wind_timer = QTimer(self)
        self._wind_timer.setInterval(16)
        self._wind_timer.timeout.connect(self._advance_wind)
        self.animation = QVariantAnimation(self)
        self.animation.setDuration(1150)
        self.animation.setEasingCurve(QEasingCurve.InOutSine)
        self.animation.valueChanged.connect(self._set_progress)
        self.animation.finished.connect(self._sync_wind)
        self._make_particles()

    def sizeHint(self):
        return QSize(300, 280)

    @staticmethod
    def _make_colors():
        table = []
        for start in LEAVES:
            a = QColor(start)
            row = []
            for end in (*QR_LEAVES, STEM):
                b = QColor(end)
                row.append([
                    QColor(
                        round(a.red() + (b.red() - a.red()) * step / 80),
                        round(a.green() + (b.green() - a.green()) * step / 80),
                        round(a.blue() + (b.blue() - a.blue()) * step / 80),
                    )
                    for step in range(81)
                ])
            table.append(row)
        return table

    def _module_color(self, x, y):
        if x < 7 and y < 7:
            return 0
        if x >= self._n - 7 and y < 7:
            return 1
        if x < 7 and y >= self._n - 7:
            return 4
        index = x + y * self._n
        return 4 if _random(index, 21) < .22 else int(_random(index, 22) * 4)

    def set_url(self, url):
        """Generate the matrix without qrcode.make(), PIL or image encoding."""
        import qrcode

        code = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=0)
        code.add_data(url, optimize=0)
        code.make(fit=True)
        matrix = code.get_matrix()
        self.animation.stop()
        self._url = url
        self._matrix = matrix
        self._n = len(matrix)
        self._progress = 0.0
        self._target = 0.0
        self._make_particles()
        self._rebuild()
        self._sync_wind()
        self.viewChanged.emit(False)
        self.setAccessibleName('Blue tree. Click here reveals the QR code for this share.')
        self.update()

    def clear(self):
        """Remove a stopped/expired link and return to the blue tree."""
        self.animation.stop()
        self._url = None
        self._matrix = []
        self._n = 0
        self._progress = 0.0
        self._target = 0.0
        self._make_particles()
        self._rebuild()
        self._sync_wind()
        self.viewChanged.emit(False)
        self.setAccessibleName('Blue tree. Create a share to enable its QR code.')
        self.update()

    def reveal(self):
        """Toggle tree/QR, reversing from the current frame if clicked mid-motion."""
        if not self._url:
            return
        self._wind_timer.stop()
        self._cache_tree()
        current = self._progress
        self.animation.stop()
        self._target = 0.0 if self._target else 1.0
        self.animation.setDuration(max(120, round(1150 * abs(self._target - current))))
        self.animation.setStartValue(current)
        self.animation.setEndValue(self._target)
        self.viewChanged.emit(bool(self._target))
        self.animation.start()
        self.setAccessibleName(
            'Animated QR code for ' + self._url if self._target else 'Blue tree'
        )

    def _set_progress(self, value):
        self._progress = float(value)
        self.update()

    progress = Property(float, lambda self: self._progress, _set_progress)

    def _make_particles(self):
        cells = [(x, y) for y, row in enumerate(self._matrix) for x, dark in enumerate(row) if dark]
        if not cells:
            cells = [(0, 0)] * 430
        points = []
        for x, y in cells:
            for _ in range(3):
                index = len(points)
                phi = _random(index, 3) * math.tau
                z = _random(index, 7) * 2 - 1
                radius = _random(index, 11) ** (1 / 3)
                belt = math.sqrt(1 - z * z)
                tx = math.cos(phi) * belt * radius * 140
                ty = z * radius * 98 - 51
                tz = math.sin(phi) * belt * radius * 90
                points.append((tx, ty + tz * .15, tz, x, y, int(_random(index, 9) * 4), 3.4 + _random(index, 4) * 1.7, self._module_color(x, y)))
        # Sort once when the link changes, never in the animation loop.
        self._particles = sorted(points, key=lambda point: point[2])

    def _new_image(self):
        ratio = self.devicePixelRatioF()
        image = QImage(max(1, round(self.width() * ratio)), max(1, round(self.height() * ratio)), QImage.Format_ARGB32_Premultiplied)
        image.setDevicePixelRatio(ratio)
        image.fill(0)
        return image

    def _rebuild(self):
        width, height = self.width(), self.height()
        scale = min(width / 440, height / 330, 1.1)
        cx, cy = width / 2, height / 2 + 6
        self._cell = max(1, int(min(width - 20, height - 16) / max(1, self._n + 8)))
        self._side = (self._n + 8) * self._cell
        self._left = round((width - self._side) / 2)
        self._top = round((height - self._side) / 2)
        self._layout = [
            (cx + tx * scale - size * scale / 2, cy + ty * scale - size * scale / 2,
             self._left + (x + 4) * self._cell, self._top + (y + 4) * self._cell,
             size * scale, shade, color)
            for tx, ty, tz, x, y, shade, size, color in self._particles
        ]
        self._apply_wind()
        self._cache_tree()
        self._qr = self._new_image()
        painter = QPainter(self._qr)
        if self._url:
            painter.fillRect(QRectF(self._left, self._top, self._side, self._side), QColor('white'))
            for y, row in enumerate(self._matrix):
                for x, dark in enumerate(row):
                    if dark:
                        index = self._module_color(x, y)
                        color = STEM if index == 4 else QR_LEAVES[index]
                        painter.fillRect(QRectF(self._left + (x+4)*self._cell, self._top + (y+4)*self._cell, self._cell, self._cell), QColor(color))
        painter.end()

    def _sync_wind(self):
        idle = self._progress <= 0 and self._target == 0 and self.animation.state() != QVariantAnimation.Running
        if self.isVisible() and idle:
            self._last_tick = self._clock.elapsed()
            if not self._wind_timer.isActive():
                self._wind_timer.start()
        else:
            self._wind_timer.stop()

    def _advance_wind(self):
        now = self._clock.elapsed()
        step = min(40, max(0, now - self._last_tick))
        self._last_tick = now
        if not self.isVisible() or self._target or self._progress > 0:
            self._wind_timer.stop()
            return
        if self.window().isMinimized():
            return
        self._wind_time += step
        self._apply_wind()
        self.update()

    def _wind_sway(self, y):
        flex = max(0, (137 - y) / 245)
        return (math.sin(self._wind_time * .00065) * 3.6 + math.sin(self._wind_time * .0011 + .8) * 1.4) * flex ** 1.4

    def _wind_point(self, point, cx, cy, scale):
        x, y = point
        return QPointF(cx + (x + self._wind_sway(y)) * scale, cy + y * scale)

    def _apply_wind(self):
        scale = min(self.width() / 440, self.height() / 330, 1.1)
        time = self._wind_time
        moving = []
        for row, particle in zip(self._layout, self._particles):
            sx, sy, dx, dy, size, shade, color = row
            tx, ty, tz = particle[:3]
            x = sx + (self._wind_sway(ty) + math.sin(time * .0017 + tx * .04 + tz * .04) * .85) * scale
            y = sy + math.cos(time * .0014 + tx * .05) * .5 * scale
            moving.append((x, y, dx, dy, size, shade, color))
        self._wind_layout = moving

    def _cache_tree(self):
        self._tree = self._new_image()
        painter = QPainter(self._tree)
        self._draw_tree(painter)
        painter.end()

    def _draw_tree(self, painter):
        scale = min(self.width() / 440, self.height() / 330, 1.1)
        cx, cy = self.width() / 2, self.height() / 2 + 6
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor('#806a44'), 12 * scale))
        painter.setBrush(QColor('#dbe5d8'))
        painter.setPen(QPen(QColor('#dbe5d8'), 0))
        painter.drawEllipse(QRectF(cx - 84 * scale, cy + 129 * scale, 168 * scale, 20 * scale))
        branches = [((0,137),(1,64),(0,8),13), ((0,77),(-18,42),(-79,-30.5),5), ((0,72),(28,37),(80,-16),5), ((0,56),(-11,2),(-33,-87.5),4), ((0,64),(26,21.25),(55,-82),4), ((0,42),(-10,-18.5),(0,-113.75),4)]
        painter.setBrush(QColor(0, 0, 0, 0))
        for start, mid, end, thickness in branches:
            painter.setPen(QPen(QColor('#806a44'), thickness * scale))
            path = QPainterPath(self._wind_point(start, cx, cy, scale))
            path.quadTo(self._wind_point(mid, cx, cy, scale), self._wind_point(end, cx, cy, scale))
            painter.drawPath(path)
        painter.setPen(QPen(QColor(0, 0, 0, 0), 0))
        for sx, sy, dx, dy, size, shade, color in self._wind_layout:
            painter.fillRect(QRectF(sx, sy, size, size), self._leaf_colors[shade])
        self._draw_drifting_leaves(painter, cx, cy, scale)

    def _draw_drifting_leaves(self, painter, cx, cy, scale):
        for index in range(5):
            phase = (self._wind_time / (12500 + index * 700) + index * .217) % 1
            opacity = math.sin(math.pi * phase) * .62
            x = cx + (-100 + _random(index, 32) * 170 + phase * 65 + math.sin(phase * 8 + index) * 7) * scale
            y = cy + (-85 + _random(index, 34) * 45 + phase * 175) * scale
            painter.save()
            painter.setOpacity(opacity)
            painter.translate(x, y)
            painter.rotate(math.degrees(phase * 3 + index))
            painter.fillRect(QRectF(-2 * scale, -1.2 * scale, 4 * scale, 2.4 * scale), self._leaf_colors[(index + 1) % 4])
            painter.restore()

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_wind()

    def hideEvent(self, event):
        self._wind_timer.stop()
        super().hideEvent(event)

    def resizeEvent(self, event):
        self._rebuild()
        super().resizeEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        value = self._progress
        if value <= 0 or not self._url:
            self._draw_tree(painter)
        elif value >= 1:
            painter.drawImage(QPointF(0, 0), self._qr)
        else:
            painter.setOpacity(value)
            painter.fillRect(QRectF(self._left, self._top, self._side, self._side), QColor('white'))
            # Fade between the cached tree and moving modules near the beginning.
            blend = min(1.0, value / .15)
            blend = blend * blend * (3 - 2 * blend)
            painter.setOpacity(1 - blend)
            painter.drawImage(QPointF(0, 0), self._tree)
            painter.setOpacity(blend)
            step = min(80, round(value * 80))
            for sx, sy, dx, dy, size, shade, color in self._wind_layout:
                side = size * (1-value) + self._cell * value
                painter.fillRect(QRectF(sx + (dx-sx)*value, sy + (dy-sy)*value, side, side), self._colors[shade][color][step])
        painter.end()

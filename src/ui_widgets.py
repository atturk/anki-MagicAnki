"""
Minimalist, native-styled UI widgets for MagicAnki:
- MagicMouseCanvas: Accurate representation of the Magic Mouse body and its actual
  capacitive touchable sub-region (from the Apple logo at the bottom of the sensor up to the top tip).
- ShortcutInput: Native QLineEdit that captures keyboard shortcuts.
- ColorPickerButton: Simple native button to pick a color via QColorDialog.
- HudOverlay: Custom-painted floating HUD widget with customizable background, text color, and font size.
"""

from __future__ import annotations

import time
from collections import deque
from typing import Callable

from aqt.qt import (
    QBrush,
    QColor,
    QColorDialog,
    QFont,
    QFontMetrics,
    QKeyEvent,
    QKeySequence,
    QLineEdit,
    QPainter,
    QPainterPath,
    QPen,
    QPointF,
    QPushButton,
    QRectF,
    Qt,
    QTimer,
    QWidget,
    pyqtSignal,
)

from .context_dispatcher import format_mac_shortcut
from .gesture_engine import CalibrationConfig
from .multitouch import TouchFrame, TouchPoint


class MagicMouseCanvas(QWidget):
    """
    Draws the Magic Mouse silhouette with:
    1. The full physical mouse outline (including the non-touchable lower tail below the Apple logo).
    2. The actual capacitive touchable sub-region starting from the Apple logo (y = 0.0)
       up to the top edge of the mouse (y = 1.0), matching the real hardware sensor layout.
    """

    def __init__(
        self,
        config: CalibrationConfig,
        on_physical_click: Callable[[str], bool] | None = None,
        compact: bool = False,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.config = config
        self.on_physical_click = on_physical_click
        self.compact = compact
        if compact:
            self.setMinimumSize(190, 330)
        else:
            self.setMinimumSize(235, 420)

        self.current_touches: list[TouchPoint] = []
        self.trail: deque[tuple[float, float, float]] = deque(maxlen=40)
        self.last_zone: str = ""

        self._repaint_timer = QTimer(self)
        self._repaint_timer.timeout.connect(self.update)
        self._repaint_timer.start(35)

    def update_touches(self, frame: TouchFrame) -> None:
        active = [t for t in frame.touches if t.state in (3, 4)]
        self.current_touches = active
        now = time.time()
        if active:
            t0 = active[0]
            self.trail.append((t0.x, t0.y, now))
            self.last_zone = self.config.classify_zone(t0.x, t0.y)
        self.update()

    def mousePressEvent(self, event) -> None:
        if self.on_physical_click is not None:
            btn = "left"
            if event.button() == Qt.MouseButton.RightButton:
                btn = "right"
            elif event.button() == Qt.MouseButton.MiddleButton:
                btn = "middle"
            if self.on_physical_click(btn):
                event.accept()
                return
        super().mousePressEvent(event)

    def wheelEvent(self, event) -> None:
        event.accept()

    @staticmethod
    def _build_touch_region_path(t_rect: QRectF) -> QPainterPath:
        """
        Builds a shape with a dome-shaped top (matching the front nose of the Magic Mouse)
        and a flat horizontal bottom with softly rounded lower corners (matching the bottom
        boundary of the capacitive sensor at the Apple logo).
        """
        path = QPainterPath()
        left = t_rect.left()
        right = t_rect.right()
        top = t_rect.top()
        bottom = t_rect.bottom()
        w = t_rect.width()
        h = t_rect.height()

        top_rx = w * 0.46
        top_ry = h * 0.30
        bot_r = min(w, h) * 0.10

        # Start at bottom-left above corner radius
        path.moveTo(left, bottom - bot_r)
        # Line up the left edge to the start of the top dome
        path.lineTo(left, top + top_ry)
        # Top-left dome curve to top center
        path.quadTo(left, top, left + w * 0.5, top)
        # Top-right dome curve
        path.quadTo(right, top, right, top + top_ry)
        # Line down the right edge
        path.lineTo(right, bottom - bot_r)
        # Bottom-right rounded corner
        path.quadTo(right, bottom, right - bot_r, bottom)
        # Flat bottom edge across the Apple logo
        path.lineTo(left + bot_r, bottom)
        # Bottom-left rounded corner
        path.quadTo(left, bottom, left, bottom - bot_r)
        path.closeSubpath()
        return path

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w = self.width()
        h = self.height()
        margin_x = 16 if self.compact else 24
        margin_y = 12 if self.compact else 18
        body_w = w - 2 * margin_x
        body_h = h - 2 * margin_y
        body_rect = QRectF(margin_x, margin_y, body_w, body_h)

        # 1. Draw the full physical Magic Mouse shell (including the non-touchable lower tail)
        body_path = QPainterPath()
        body_path.addRoundedRect(body_rect, body_w * 0.45, body_h * 0.24)
        painter.setPen(QPen(QColor(210, 210, 216), 1.2))
        painter.setBrush(QBrush(QColor(232, 232, 237)))
        painter.drawPath(body_path)

        # 2. Define the Touchable Sub-Region (top ~78% of the mouse, from the Apple logo up to the nose)
        inset_x = body_w * 0.035
        inset_top = body_h * 0.012
        touch_h = body_h * 0.77
        touch_rect = QRectF(
            body_rect.left() + inset_x,
            body_rect.top() + inset_top,
            body_w - 2 * inset_x,
            touch_h,
        )
        touch_path = self._build_touch_region_path(touch_rect)

        def to_px(nx: float, ny: float) -> QPointF:
            # Clamp normalized coordinates to [0..1] inside the touchable sub-region
            cx = max(0.0, min(1.0, nx))
            cy = max(0.0, min(1.0, ny))
            px = touch_rect.left() + cx * touch_rect.width()
            py = touch_rect.bottom() - cy * touch_rect.height()
            return QPointF(px, py)

        painter.save()
        painter.setClipPath(touch_path)

        # Fill the touchable sub-region in a lighter, crisp surface color
        painter.fillRect(touch_rect, QColor(248, 248, 252))

        y_front_px = touch_rect.bottom() - self.config.front_y_split * touch_rect.height()
        y_apple_px = touch_rect.bottom() - self.config.apple_y_split * touch_rect.height()
        x_left_px = touch_rect.left() + self.config.left_x_split * touch_rect.width()
        x_right_px = touch_rect.left() + self.config.right_x_split * touch_rect.width()

        zone_rects = {
            "LEFT": QRectF(
                touch_rect.left(),
                touch_rect.top(),
                x_left_px - touch_rect.left(),
                y_front_px - touch_rect.top(),
            ),
            "MIDDLE": QRectF(
                x_left_px,
                touch_rect.top(),
                x_right_px - x_left_px,
                y_front_px - touch_rect.top(),
            ),
            "RIGHT": QRectF(
                x_right_px,
                touch_rect.top(),
                touch_rect.right() - x_right_px,
                y_front_px - touch_rect.top(),
            ),
            "ABOVE_APPLE": QRectF(
                touch_rect.left(),
                y_front_px,
                touch_rect.width(),
                y_apple_px - y_front_px,
            ),
            "ON_APPLE": QRectF(
                touch_rect.left(),
                y_apple_px,
                touch_rect.width(),
                touch_rect.bottom() - y_apple_px,
            ),
        }

        if self.current_touches and self.last_zone in zone_rects:
            painter.fillRect(zone_rects[self.last_zone], QColor(0, 122, 255, 42))

        pen_div = QPen(QColor(180, 180, 190), 1.0, Qt.PenStyle.DashLine)
        painter.setPen(pen_div)
        painter.drawLine(QPointF(touch_rect.left(), y_front_px), QPointF(touch_rect.right(), y_front_px))
        painter.drawLine(QPointF(touch_rect.left(), y_apple_px), QPointF(touch_rect.right(), y_apple_px))
        painter.drawLine(QPointF(x_left_px, touch_rect.top()), QPointF(x_left_px, y_front_px))
        painter.drawLine(QPointF(x_right_px, touch_rect.top()), QPointF(x_right_px, y_front_px))

        font = painter.font()
        font.setPointSize(9 if self.compact else 10)
        painter.setFont(font)
        painter.setPen(QColor(110, 110, 120))

        painter.drawText(zone_rects["LEFT"].adjusted(4, 12, -2, 0), Qt.AlignmentFlag.AlignCenter, "Left")
        painter.drawText(zone_rects["MIDDLE"].adjusted(2, 8, -2, 0), Qt.AlignmentFlag.AlignCenter, "Middle")
        painter.drawText(zone_rects["RIGHT"].adjusted(2, 12, -4, 0), Qt.AlignmentFlag.AlignCenter, "Right")
        painter.drawText(zone_rects["ABOVE_APPLE"], Qt.AlignmentFlag.AlignCenter, "Above Apple")

        # Apple logo positioned at the bottom of the touchable area (On Apple zone)
        on_apple_rect = zone_rects["ON_APPLE"]
        font_apple = painter.font()
        font_apple.setPointSize(20 if self.compact else 25)
        painter.setFont(font_apple)
        painter.setPen(QColor(150, 150, 160))
        painter.drawText(
            on_apple_rect.adjusted(0, 0, 0, -on_apple_rect.height() * 0.22),
            Qt.AlignmentFlag.AlignCenter,
            "",
        )

        painter.setFont(font)
        painter.setPen(QColor(110, 110, 120))
        painter.drawText(
            on_apple_rect.adjusted(0, on_apple_rect.height() * 0.52, 0, 0),
            Qt.AlignmentFlag.AlignCenter,
            "On Apple",
        )

        # Swipe trail
        now = time.time()
        pts = [(nx, ny, ts) for (nx, ny, ts) in self.trail if now - ts < 0.55]
        for i in range(1, len(pts)):
            age = now - pts[i][2]
            alpha = max(0, int(185 * (1.0 - age / 0.55)))
            p1 = to_px(pts[i - 1][0], pts[i - 1][1])
            p2 = to_px(pts[i][0], pts[i][1])
            pen_trail = QPen(QColor(0, 122, 255, alpha), 2.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(pen_trail)
            painter.drawLine(p1, p2)

        # Active finger dots
        for t in self.current_touches:
            pt = to_px(t.x, t.y)
            radius = max(10.0, min(22.0, 10.0 + t.z_total * 5.0))
            painter.setPen(QPen(QColor(255, 255, 255), 1.5))
            painter.setBrush(QBrush(QColor(0, 122, 255, 215)))
            painter.drawEllipse(pt, radius, radius)

        painter.restore()

        # Border of the touchable sub-region
        border_color = QColor(0, 122, 255) if self.current_touches else QColor(165, 165, 175)
        painter.setPen(QPen(border_color, 1.6))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(touch_path)


class ShortcutInput(QLineEdit):
    """
    Native QLineEdit that records a keyboard shortcut when focused and displays it
    with standard macOS symbols (e.g. ⌥⌘P, ⌘Z, Space).
    """

    shortcut_changed = pyqtSignal(str)

    def __init__(self, initial_shortcut: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self._shortcut = initial_shortcut
        self.setReadOnly(True)
        self.setPlaceholderText("Clicca e premi i tasti...")
        self._refresh_text()

    @property
    def shortcut_str(self) -> str:
        return self._shortcut

    @shortcut_str.setter
    def shortcut_str(self, val: str) -> None:
        self._shortcut = val
        self._refresh_text()

    def _refresh_text(self) -> None:
        self.setText(format_mac_shortcut(self._shortcut))

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        if key in (
            Qt.Key.Key_Control,
            Qt.Key.Key_Shift,
            Qt.Key.Key_Alt,
            Qt.Key.Key_Meta,
            Qt.Key.Key_unknown,
        ):
            return

        if key in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete) and event.modifiers() == Qt.KeyboardModifier.NoModifier:
            self._shortcut = ""
            self._refresh_text()
            self.shortcut_changed.emit("")
            event.accept()
            return

        if key == Qt.Key.Key_Escape and event.modifiers() == Qt.KeyboardModifier.NoModifier:
            self.clearFocus()
            event.accept()
            return

        # Strip KeypadModifier on macOS so arrow keys record as 'Up'/'Down' instead of 'Num+Up'/'Num+Down'
        mods = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        seq = QKeySequence(int(mods.value) | int(key))
        seq_str = seq.toString(QKeySequence.SequenceFormat.PortableText)
        if seq_str:
            self._shortcut = seq_str
            self._refresh_text()
            self.shortcut_changed.emit(self._shortcut)
        event.accept()


class ColorPickerButton(QPushButton):
    """
    Clean button that displays a color hex value and opens the native macOS QColorDialog.
    """

    color_changed = pyqtSignal(str)

    def __init__(self, initial_color: str = "#202024", parent: QWidget | None = None):
        super().__init__(parent)
        self._color = initial_color
        self._update_display()
        self.clicked.connect(self._pick_color)

    @property
    def color_hex(self) -> str:
        return self._color

    @color_hex.setter
    def color_hex(self, val: str) -> None:
        self._color = val
        self._update_display()

    def _update_display(self) -> None:
        self.setText(self._color.upper())

    def _pick_color(self) -> None:
        initial = QColor(self._color)
        chosen = QColorDialog.getColor(initial, self, "Seleziona colore")
        if chosen.isValid():
            self._color = chosen.name()
            self._update_display()
            self.color_changed.emit(self._color)


class HudOverlay(QWidget):
    """
    Custom-painted floating HUD overlay on macOS.
    Draws its own rounded background box via QPainter so Qt's WA_TranslucentBackground
    always renders the background reliably, with customizable colors and font size.
    """

    def __init__(self):
        super().__init__(None)
        self.setWindowFlags(
            Qt.WindowType.ToolTip
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        self._text: str = ""
        self._show_bg: bool = True
        self._bg_color: QColor = QColor("#202024")
        self._text_color: QColor = QColor("#ffffff")
        self._font_size: int = 18

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.hide)

    def show_message(
        self,
        text: str,
        parent_win: QWidget | None,
        duration_ms: int = 900,
        position: str = "bottom",
        show_bg: bool = True,
        bg_color: str = "#202024",
        text_color: str = "#ffffff",
        font_size: int = 18,
    ) -> None:
        if not text:
            return
        self._text = text
        self._show_bg = show_bg
        c_bg = QColor(bg_color)
        if not c_bg.isValid():
            c_bg = QColor("#202024")
        c_bg.setAlpha(235)
        self._bg_color = c_bg

        c_txt = QColor(text_color)
        if not c_txt.isValid():
            c_txt = QColor("#ffffff")
        self._text_color = c_txt
        self._font_size = max(10, min(64, int(font_size)))

        font = QFont()
        font.setPointSize(self._font_size)
        font.setBold(True)
        fm = QFontMetrics(font)
        text_rect = fm.boundingRect(self._text)

        pad_x = max(18, int(self._font_size * 1.1))
        pad_y = max(10, int(self._font_size * 0.55))
        w = text_rect.width() + pad_x * 2
        h = text_rect.height() + pad_y * 2
        self.setFixedSize(w, h)

        if parent_win is not None:
            geom = parent_win.geometry()
            x = geom.x() + (geom.width() - w) // 2
            if position == "top":
                y = geom.y() + 65
            elif position == "center":
                y = geom.y() + (geom.height() - h) // 2
            else:
                y = geom.y() + geom.height() - h - 75
            self.move(x, y)

        self.update()
        self.show()
        self.raise_()
        self._hide_timer.start(max(300, duration_ms))

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0)
        if self._show_bg:
            radius = min(14.0, rect.height() * 0.35)
            painter.setPen(QPen(QColor(255, 255, 255, 45), 1.0))
            painter.setBrush(QBrush(self._bg_color))
            painter.drawRoundedRect(rect, radius, radius)

        font = painter.font()
        font.setPointSize(self._font_size)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(self._text_color)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self._text)

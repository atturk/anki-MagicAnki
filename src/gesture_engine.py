"""
Gesture, Multi-Tap Sequence (Combo), and Continuous Zone-Path Recognizer for MagicAnki.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Callable

from aqt.qt import QObject, QTimer, pyqtSignal

from .multitouch import TouchFrame


@dataclass
class CalibrationConfig:
    combo_window_ms: int = 320
    tap_max_duration_ms: int = 240
    hold_min_duration_ms: int = 550
    tap_max_move: float = 0.09
    swipe_min_distance: float = 0.14
    front_y_split: float = 0.54
    apple_y_split: float = 0.22
    left_x_split: float = 0.36
    right_x_split: float = 0.64

    @classmethod
    def from_dict(cls, data: dict) -> "CalibrationConfig":
        cfg = cls()
        for k, v in data.items():
            if hasattr(cfg, k):
                setattr(cfg, k, v)
        return cfg

    def to_dict(self) -> dict:
        return {
            "combo_window_ms": int(self.combo_window_ms),
            "tap_max_duration_ms": int(self.tap_max_duration_ms),
            "hold_min_duration_ms": int(self.hold_min_duration_ms),
            "tap_max_move": round(float(self.tap_max_move), 3),
            "swipe_min_distance": round(float(self.swipe_min_distance), 3),
            "front_y_split": round(float(self.front_y_split), 3),
            "apple_y_split": round(float(self.apple_y_split), 3),
            "left_x_split": round(float(self.left_x_split), 3),
            "right_x_split": round(float(self.right_x_split), 3),
        }

    def classify_zone(self, x: float, y: float) -> str:
        """Maps normalized (x, y) on the Magic Mouse shell to a named ergonomic zone."""
        if y >= self.front_y_split:
            if x < self.left_x_split:
                return "LEFT"
            elif x > self.right_x_split:
                return "RIGHT"
            else:
                return "MIDDLE"
        elif y >= self.apple_y_split:
            if x < 0.22:
                return "LEFT"
            elif x > 0.78:
                return "RIGHT"
            return "ABOVE_APPLE"
        else:
            return "ON_APPLE"


@dataclass
class GestureEvent:
    gesture_id: str
    steps: list[str]
    zone: str
    start_xy: tuple[float, float]
    end_xy: tuple[float, float]
    duration_ms: int
    timestamp: float
    alt_path_id: str = ""            # e.g. "PATH: MIDDLE -> RIGHT -> LEFT" when multiple zones were traversed
    zone_sequence: list[str] = field(default_factory=list)


HUMAN_GESTURE_LABELS: dict[str, str] = {
    "1F_SWIPE_LEFT": "1 Finger Swipe Left",
    "1F_SWIPE_RIGHT": "1 Finger Swipe Right",
    "1F_SWIPE_UP": "1 Finger Swipe Up",
    "1F_SWIPE_DOWN": "1 Finger Swipe Down",
    "1F_TAP_LEFT": "1 Finger Tap Left",
    "1F_TAP_MIDDLE": "1 Finger Tap Middle",
    "1F_TAP_RIGHT": "1 Finger Tap Right",
    "1F_TAP_ABOVE_APPLE": "1 Finger Tap Above Apple",
    "1F_TAP_ON_APPLE": "1 Finger Tap On Apple",
    "1F_CLICK_LEFT": "1 Finger Click Left",
    "1F_CLICK_MIDDLE": "1 Finger Middle Click",
    "1F_CLICK_RIGHT": "1 Finger Click Right",
    "1F_CLICK_ABOVE_APPLE": "1 Finger Click Above Apple",
    "1F_CLICK_ON_APPLE": "1 Finger Click On Apple",
    "1F_HOLD_LEFT": "1 Finger Hold Left",
    "1F_HOLD_MIDDLE": "1 Finger Hold Middle",
    "1F_HOLD_RIGHT": "1 Finger Hold Right",
    "1F_HOLD_ABOVE_APPLE": "1 Finger Hold Above Apple",
    "1F_HOLD_ON_APPLE": "1 Finger Hold On Apple",
}


def format_gesture_label(gesture_id: str) -> str:
    if gesture_id in HUMAN_GESTURE_LABELS:
        return HUMAN_GESTURE_LABELS[gesture_id]
    if gesture_id.startswith("PATH: "):
        return f"Path: {gesture_id[6:]}"
    if " + " in gesture_id:
        parts = gesture_id.split(" + ")
        if len(parts) == 2 and parts[0] == parts[1]:
            base = HUMAN_GESTURE_LABELS.get(parts[0], parts[0])
            return f"Double {base}"
        return " + ".join(HUMAN_GESTURE_LABELS.get(p, p) for p in parts)
    return gesture_id


class GestureEngine(QObject):
    """
    Processes TouchFrame streams + physical mouse button presses on the Magic Mouse
    to emit atomic gestures, continuous zone paths (e.g. PATH: MIDDLE -> RIGHT -> LEFT),
    and multi-step timed combos within `combo_window_ms`.
    """

    atomic_detected = pyqtSignal(object)    # GestureEvent
    gesture_committed = pyqtSignal(object)  # GestureEvent
    sequence_pending = pyqtSignal(str)      # Pending combo string

    def __init__(
        self,
        config: CalibrationConfig,
        get_active_rules_fn: Callable[[], list[dict]],
        parent: QObject | None = None,
    ):
        super().__init__(parent)
        self.config = config
        self._get_active_rules = get_active_rules_fn
        self.recorder_mode: bool = False  # When True, waits `combo_window_ms` so user can record multi-tap combos

        # Touch session tracking
        self._session_active: bool = False
        self._session_start_time: float = 0.0
        self._last_touch_timestamp: float = 0.0
        self._max_fingers: int = 0
        self._start_points: dict[int, tuple[float, float]] = {}
        self._last_points: dict[int, tuple[float, float]] = {}
        self._max_displacement: float = 0.0
        self._physical_click_occurred: bool = False
        self._hold_fired: bool = False
        self._last_active_zone: str = "ABOVE_APPLE"
        self._last_active_xy: tuple[float, float] = (0.5, 0.45)

        # Zone path tracking during a single slide (e.g. MIDDLE -> RIGHT -> LEFT)
        self._visited_zones: list[str] = []
        self._candidate_zone: str = ""
        self._candidate_zone_count: int = 0

        # Sequence / Combo buffer
        self._combo_steps: list[GestureEvent] = []
        self._combo_timer = QTimer(self)
        self._combo_timer.setSingleShot(True)
        self._combo_timer.timeout.connect(self._flush_combo_buffer)

        # Hold detection timer
        self._hold_timer = QTimer(self)
        self._hold_timer.setSingleShot(True)
        self._hold_timer.timeout.connect(self._on_hold_timeout)

    @property
    def is_finger_on_magic_mouse(self) -> bool:
        """
        True ONLY when a finger is currently touching the Magic Mouse (or lifted within the last 35ms).
        Guarantees that MacBook Trackpad clicks/scrolls are NEVER mistaken for Magic Mouse inputs.
        """
        if self._session_active and self._last_points:
            return True
        if (time.time() - self._last_touch_timestamp) < 0.035 and self._last_points:
            return True
        return False

    def notify_physical_click(self, button: str = "left") -> bool:
        """
        Called when a physical mouse click occurs.
        Returns True if and only if a finger is on the Magic Mouse surface (so the click
        came from the Magic Mouse and not the MacBook Trackpad).
        """
        if not self.is_finger_on_magic_mouse:
            return False

        self._physical_click_occurred = True
        self._hold_timer.stop()

        n_fingers = max(1, len(self._last_points))
        avg_x = sum(p[0] for p in self._last_points.values()) / len(self._last_points)
        avg_y = sum(p[1] for p in self._last_points.values()) / len(self._last_points)
        zone = self.config.classify_zone(avg_x, avg_y)
        xy = (avg_x, avg_y)

        if button == "right" and zone != "RIGHT":
            gesture_id = f"{n_fingers}F_CLICK_RIGHT"
        else:
            gesture_id = f"{n_fingers}F_CLICK_{zone}"

        ev = GestureEvent(
            gesture_id=gesture_id,
            steps=[gesture_id],
            zone=zone,
            start_xy=xy,
            end_xy=xy,
            duration_ms=int((time.time() - self._session_start_time) * 1000) if self._session_active else 0,
            timestamp=time.time(),
            zone_sequence=[zone],
        )
        self._handle_atomic_event(ev)
        return True

    def process_frame(self, frame: TouchFrame) -> None:
        active_touches = [t for t in frame.touches if t.state in (3, 4)]
        now = time.time()

        if active_touches:
            self._last_touch_timestamp = now
            first = active_touches[0]
            curr_zone = self.config.classify_zone(first.x, first.y)

            if not self._session_active:
                self._session_active = True
                self._session_start_time = now
                self._max_fingers = len(active_touches)
                self._start_points = {t.finger_id: (t.x, t.y) for t in active_touches}
                self._last_points = dict(self._start_points)
                self._max_displacement = 0.0
                self._physical_click_occurred = False
                self._hold_fired = False
                self._last_active_xy = (first.x, first.y)
                self._last_active_zone = curr_zone

                self._visited_zones = [curr_zone]
                self._candidate_zone = curr_zone
                self._candidate_zone_count = 1

                self._hold_timer.start(self.config.hold_min_duration_ms)
            else:
                self._max_fingers = max(self._max_fingers, len(active_touches))
                for t in active_touches:
                    if t.finger_id not in self._start_points:
                        self._start_points[t.finger_id] = (t.x, t.y)
                    self._last_points[t.finger_id] = (t.x, t.y)
                    sx, sy = self._start_points[t.finger_id]
                    dist = math.hypot(t.x - sx, t.y - sy)
                    if dist > self._max_displacement:
                        self._max_displacement = dist

                self._last_active_xy = (first.x, first.y)
                self._last_active_zone = curr_zone

                # Debounced zone transition tracking (requires 2 consecutive frames in new zone)
                if curr_zone == self._candidate_zone:
                    self._candidate_zone_count += 1
                    if self._candidate_zone_count >= 2 and (
                        not self._visited_zones or self._visited_zones[-1] != curr_zone
                    ):
                        self._visited_zones.append(curr_zone)
                else:
                    self._candidate_zone = curr_zone
                    self._candidate_zone_count = 1

                if self._max_displacement > self.config.tap_max_move:
                    self._hold_timer.stop()
        else:
            if self._session_active:
                self._hold_timer.stop()
                self._finalize_touch_session(now)
                self._session_active = False

    def _on_hold_timeout(self) -> None:
        if not self._session_active or self._physical_click_occurred or self._hold_fired:
            return
        if self._max_displacement <= self.config.tap_max_move:
            self._hold_fired = True
            n_fingers = min(self._max_fingers, 3)
            zone = self._last_active_zone
            gesture_id = f"{n_fingers}F_HOLD_{zone}"
            ev = GestureEvent(
                gesture_id=gesture_id,
                steps=[gesture_id],
                zone=zone,
                start_xy=self._last_active_xy,
                end_xy=self._last_active_xy,
                duration_ms=self.config.hold_min_duration_ms,
                timestamp=time.time(),
                zone_sequence=list(self._visited_zones),
            )
            self._handle_atomic_event(ev)

    def _finalize_touch_session(self, now: float) -> None:
        if self._physical_click_occurred or self._hold_fired:
            return

        duration_ms = int((now - self._session_start_time) * 1000)
        if not self._start_points or not self._last_points:
            return

        common_ids = [fid for fid in self._start_points if fid in self._last_points]
        if not common_ids:
            return

        sx = sum(self._start_points[fid][0] for fid in common_ids) / len(common_ids)
        sy = sum(self._start_points[fid][1] for fid in common_ids) / len(common_ids)
        ex = sum(self._last_points[fid][0] for fid in common_ids) / len(common_ids)
        ey = sum(self._last_points[fid][1] for fid in common_ids) / len(common_ids)

        dx = ex - sx
        dy = ey - sy
        dist = math.hypot(dx, dy)
        n_fingers = min(max(1, self._max_fingers), 3)
        start_zone = self.config.classify_zone(sx, sy)

        gesture_id: str | None = None
        alt_path_id: str = ""

        if len(self._visited_zones) >= 2:
            alt_path_id = "PATH: " + " -> ".join(self._visited_zones)

        # 1. Check if a multi-zone path or directional swipe occurred
        if (dist >= self.config.swipe_min_distance or len(self._visited_zones) >= 3) and duration_ms <= 1200:
            if abs(dx) > abs(dy) * 1.15:
                direction = "RIGHT" if dx > 0 else "LEFT"
            elif abs(dy) > abs(dx) * 1.15:
                direction = "UP" if dy > 0 else "DOWN"
            else:
                direction = "RIGHT" if dx > 0 else "LEFT"
            swipe_id = f"{n_fingers}F_SWIPE_{direction}"

            # If an enabled rule in the active screen specifically binds `alt_path_id`,
            # promote `alt_path_id` as the primary gesture_id!
            if alt_path_id and self._is_gesture_or_prefix_bound(alt_path_id):
                gesture_id = alt_path_id
            elif len(self._visited_zones) >= 3 and self.recorder_mode:
                # In recorder mode, if the user deliberately zig-zagged across 3+ zones (e.g. MIDDLE -> RIGHT -> LEFT),
                # default to the PATH id while still offering the simple swipe!
                gesture_id = alt_path_id
            else:
                gesture_id = swipe_id

        # 2. Check for light Tap
        elif self._max_displacement <= self.config.tap_max_move and duration_ms <= self.config.tap_max_duration_ms:
            if n_fingers == 1:
                gesture_id = f"1F_TAP_{start_zone}"
            else:
                gesture_id = f"{n_fingers}F_TAP"

        if gesture_id:
            ev = GestureEvent(
                gesture_id=gesture_id,
                steps=[gesture_id],
                zone=start_zone,
                start_xy=(sx, sy),
                end_xy=(ex, ey),
                duration_ms=duration_ms,
                timestamp=now,
                alt_path_id=alt_path_id,
                zone_sequence=list(self._visited_zones),
            )
            self._handle_atomic_event(ev)

    def _is_gesture_or_prefix_bound(self, candidate: str) -> bool:
        for rule in self._get_active_rules():
            if not rule.get("enabled", True):
                continue
            g = rule.get("gesture", "")
            if g == candidate or g.startswith(candidate + " + "):
                return True
        return False

    def _has_longer_combo_prefix(self, candidate_steps: list[str]) -> bool:
        if self.recorder_mode and len(candidate_steps) < 3:
            return True

        prefix = " + ".join(candidate_steps) + " + "
        for rule in self._get_active_rules():
            if not rule.get("enabled", True):
                continue
            if rule.get("gesture", "").startswith(prefix):
                return True
        return False

    def _handle_atomic_event(self, ev: GestureEvent) -> None:
        self.atomic_detected.emit(ev)
        self._combo_timer.stop()
        self._combo_steps.append(ev)

        current_steps = [s.gesture_id for s in self._combo_steps]
        if self._has_longer_combo_prefix(current_steps):
            self.sequence_pending.emit(" + ".join(current_steps) + " …")
            self._combo_timer.start(self.config.combo_window_ms)
        else:
            self._flush_combo_buffer()

    def _flush_combo_buffer(self) -> None:
        if not self._combo_steps:
            return
        steps = [s.gesture_id for s in self._combo_steps]
        first = self._combo_steps[0]
        last = self._combo_steps[-1]

        combined_id = " + ".join(steps)
        total_duration = int((last.timestamp - first.timestamp) * 1000) + first.duration_ms

        final_ev = GestureEvent(
            gesture_id=combined_id,
            steps=steps,
            zone=first.zone,
            start_xy=first.start_xy,
            end_xy=last.end_xy,
            duration_ms=total_duration,
            timestamp=last.timestamp,
            alt_path_id=first.alt_path_id if len(steps) == 1 else "",
            zone_sequence=first.zone_sequence if len(steps) == 1 else [],
        )
        self._combo_steps.clear()
        self.sequence_pending.emit("")
        self.gesture_committed.emit(final_ev)

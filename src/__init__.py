"""
MagicAnki — Apple Magic Mouse gestures and shortcuts for Anki on macOS.
"""

from __future__ import annotations

import copy
import json
import os
from typing import Any

from aqt import gui_hooks, mw
from aqt.qt import (
    QAction,
    QApplication,
    QEvent,
    QKeySequence,
    QObject,
    QShortcut,
    Qt,
    qconnect,
)

from .config_dialog import MagicAnkiConfigDialog
from .context_dispatcher import (
    execute_rule,
    get_active_screen_id,
)
from .gesture_engine import CalibrationConfig, GestureEngine, GestureEvent
from .multitouch import MagicMouseListener
from .ui_widgets import HudOverlay

ADDON_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CONFIG_PATH = os.path.join(ADDON_DIR, "config.json")


def _load_default_config() -> dict[str, Any]:
    try:
        with open(DEFAULT_CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"enabled": True, "profiles": {}}


class MagicAnkiController(QObject):
    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self.default_config = _load_default_config()
        self.config = self._load_config()
        self.cal_config = CalibrationConfig.from_dict(self.config.get("calibration", {}))

        self.listener = MagicMouseListener(parent=self)
        self.engine = GestureEngine(
            config=self.cal_config,
            get_active_rules_fn=self._get_current_active_rules,
            parent=self,
        )
        self.hud = HudOverlay()
        self._config_dialog_open = False
        self._toggle_shortcut_main: QShortcut | None = None

        self.listener.frame_received.connect(self.engine.process_frame)
        self.engine.gesture_committed.connect(self._on_gesture_committed)

    def _load_config(self) -> dict[str, Any]:
        cfg = copy.deepcopy(self.default_config)
        if mw is not None:
            user_cfg = mw.addonManager.getConfig(__name__)
            if isinstance(user_cfg, dict):
                cfg.update(user_cfg)
        return cfg

    def save_config(self, new_config: dict[str, Any]) -> None:
        self.config = copy.deepcopy(new_config)
        self.cal_config = CalibrationConfig.from_dict(self.config.get("calibration", {}))
        self.engine.config = self.cal_config
        if mw is not None:
            mw.addonManager.writeConfig(__name__, self.config)
        self._setup_toggle_shortcut()

    def setup_ui_and_hooks(self) -> None:
        if mw is None:
            return

        self.menu_action = QAction("MagicAnki Options...", mw)
        qconnect(self.menu_action.triggered, self.open_config_dialog)
        mw.form.menuTools.addAction(self.menu_action)

        mw.addonManager.setConfigAction(__name__, self.open_config_dialog)
        self._setup_toggle_shortcut()

        if mw.app is not None:
            mw.app.installEventFilter(self)

        gui_hooks.profile_did_open.append(self.start_listener)
        gui_hooks.profile_will_close.append(self.stop_listener)

        if mw.col is not None:
            self.start_listener()

    def _setup_toggle_shortcut(self) -> None:
        if mw is None:
            return
        sc_str = self.config.get("toggle_shortcut", "Ctrl+Shift+M")
        if self._toggle_shortcut_main is not None:
            self._toggle_shortcut_main.setEnabled(False)
            self._toggle_shortcut_main.deleteLater()
            self._toggle_shortcut_main = None

        if sc_str:
            self._toggle_shortcut_main = QShortcut(QKeySequence(sc_str), mw)
            self._toggle_shortcut_main.setContext(Qt.ShortcutContext.ApplicationShortcut)
            self._toggle_shortcut_main.activated.connect(self.toggle_remote_mode)

    def _show_hud(self, text: str, duration_override: int | None = None) -> None:
        active_win = QApplication.activeWindow() or mw
        self.hud.show_message(
            text=text,
            parent_win=active_win,
            duration_ms=duration_override or int(self.config.get("hud_duration_ms", 900)),
            position=self.config.get("hud_position", "bottom"),
            show_bg=bool(self.config.get("hud_show_bg", True)),
            bg_color=str(self.config.get("hud_bg_color", "#202024")),
            text_color=str(self.config.get("hud_text_color", "#ffffff")),
            font_size=int(self.config.get("hud_font_size", 18)),
        )

    def toggle_remote_mode(self) -> None:
        new_state = not self.config.get("enabled", True)
        self.config["enabled"] = new_state
        if mw is not None:
            mw.addonManager.writeConfig(__name__, self.config)

        msg = "MagicAnki attivo" if new_state else "MagicAnki in pausa"
        self._show_hud(msg, duration_override=1000)

    def start_listener(self) -> None:
        self.listener.start()

    def stop_listener(self) -> None:
        self.listener.stop()

    def open_config_dialog(self) -> None:
        if mw is None:
            return
        self._config_dialog_open = True
        try:
            dlg = MagicAnkiConfigDialog(
                config=self.config,
                default_config=self.default_config,
                cal_config=self.cal_config,
                listener=self.listener,
                engine=self.engine,
                hud=self.hud,
                on_save_callback=self.save_config,
                parent=mw,
            )
            dlg.exec()
        finally:
            self._config_dialog_open = False

    def _get_current_active_rules(self) -> list[dict]:
        if self._config_dialog_open:
            return []
        screen_id = get_active_screen_id(self.config)
        if not screen_id:
            return []
        return self.config.get("profiles", {}).get(screen_id, [])

    def _on_gesture_committed(self, ev: GestureEvent) -> None:
        if self._config_dialog_open:
            return

        screen_id = get_active_screen_id(self.config)
        if not screen_id:
            return

        rules = self.config.get("profiles", {}).get(screen_id, [])
        matched_rule: dict | None = None

        for rule in rules:
            if not rule.get("enabled", True):
                continue
            if rule.get("gesture") == ev.gesture_id:
                matched_rule = rule
                break

        if matched_rule is None and ev.alt_path_id:
            for rule in rules:
                if not rule.get("enabled", True):
                    continue
                if rule.get("gesture") == ev.alt_path_id:
                    matched_rule = rule
                    break

        if matched_rule is None:
            return

        executed = execute_rule(matched_rule, screen_id)
        if executed and self.config.get("show_hud", True):
            hud_txt = matched_rule.get("hud", "").strip()
            if hud_txt:
                self._show_hud(hud_txt)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if self._config_dialog_open:
            return False

        ev_type = event.type()

        if ev_type == QEvent.Type.MouseButtonPress:
            if not self.config.get("intercept_magic_mouse_clicks", True):
                return False
            if not self.engine.is_finger_on_magic_mouse:
                return False
            screen_id = get_active_screen_id(self.config)
            if not screen_id:
                return False

            btn = "left"
            if hasattr(event, "button"):
                if event.button() == Qt.MouseButton.RightButton:
                    btn = "right"
                elif event.button() == Qt.MouseButton.MiddleButton:
                    btn = "middle"

            if self.engine.notify_physical_click(btn):
                return True

        elif ev_type == QEvent.Type.MouseButtonRelease:
            if (
                self.config.get("intercept_magic_mouse_clicks", True)
                and self.engine.is_finger_on_magic_mouse
                and get_active_screen_id(self.config) is not None
            ):
                return True

        elif ev_type == QEvent.Type.Wheel:
            if (
                self.config.get("block_native_scroll", False)
                and self.engine.is_finger_on_magic_mouse
                and get_active_screen_id(self.config) is not None
            ):
                return True

        return False


_controller: MagicAnkiController | None = None


def init_addon() -> None:
    global _controller
    if mw is None:
        return
    _controller = MagicAnkiController(parent=mw)
    _controller.setup_ui_and_hooks()
    setattr(mw, "magic_anki", _controller)


init_addon()

"""
Minimal, native-styled Configuration Dialog for MagicAnki.
"""

from __future__ import annotations

import copy
import json
from typing import Callable

from aqt.qt import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QSlider,
    QSpinBox,
    Qt,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .context_dispatcher import BUILTIN_ACTIONS, SCREEN_LABELS, format_mac_shortcut
from .gesture_engine import (
    HUMAN_GESTURE_LABELS,
    CalibrationConfig,
    GestureEngine,
    GestureEvent,
    format_gesture_label,
)
from .multitouch import MagicMouseListener, TouchFrame
from .ui_widgets import ColorPickerButton, HudOverlay, MagicMouseCanvas, ShortcutInput


class GestureRecorderDialog(QDialog):
    """
    Minimal dialog to record or select a gesture and bind it to a shortcut or Anki action.
    """

    def __init__(
        self,
        config_cal: CalibrationConfig,
        listener: MagicMouseListener,
        engine: GestureEngine,
        initial_rule: dict | None = None,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.setWindowTitle("Configura gesto")
        self.resize(620, 410)

        self.config_cal = config_cal
        self.listener = listener
        self.engine = engine
        self._prev_recorder_mode = self.engine.recorder_mode
        self.engine.recorder_mode = True

        self.rule_data: dict = copy.deepcopy(initial_rule) if initial_rule else {
            "enabled": True,
            "gesture": "1F_SWIPE_LEFT",
            "action_type": "shortcut",
            "shortcut": "Space",
            "anki_action": "",
            "description": "",
            "hud": "",
        }

        self._last_swipe_candidate: str = ""
        self._last_path_candidate: str = ""
        self._append_mode: bool = False

        self._build_ui()
        self._load_initial_values()

        self.listener.frame_received.connect(self._on_frame)
        self.engine.gesture_committed.connect(self._on_gesture_recorded)

    def _build_ui(self) -> None:
        root = QHBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(20)

        self.canvas = MagicMouseCanvas(
            config=self.config_cal,
            on_physical_click=self.engine.notify_physical_click,
            compact=True,
            parent=self,
        )
        root.addWidget(self.canvas, stretch=2)

        right_col = QVBoxLayout()
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)

        self.txt_gesture = QLineEdit()
        form.addRow("Gesto rilevato", self.txt_gesture)

        self.cmb_preset_gesture = QComboBox()
        self.cmb_preset_gesture.addItem("Seleziona da elenco...", "")
        for g_code, g_label in HUMAN_GESTURE_LABELS.items():
            self.cmb_preset_gesture.addItem(g_label, g_code)
        self.cmb_preset_gesture.addItem("Path: MIDDLE -> RIGHT -> LEFT", "PATH: MIDDLE -> RIGHT -> LEFT")
        self.cmb_preset_gesture.addItem("Path: LEFT -> MIDDLE -> RIGHT", "PATH: LEFT -> MIDDLE -> RIGHT")
        self.cmb_preset_gesture.addItem("Double 1 Finger Tap Above Apple", "1F_TAP_ABOVE_APPLE + 1F_TAP_ABOVE_APPLE")
        self.cmb_preset_gesture.addItem("Double 1 Finger Tap On Apple", "1F_TAP_ON_APPLE + 1F_TAP_ON_APPLE")
        self.cmb_preset_gesture.currentIndexChanged.connect(self._on_preset_selected)
        form.addRow("Predefiniti", self.cmb_preset_gesture)

        self.btn_append = QPushButton("Concatena gesto successivo")
        self.btn_append.setCheckable(True)
        self.btn_append.toggled.connect(self._on_append_toggled)
        form.addRow("", self.btn_append)

        self.path_choice_frame = QFrame()
        path_layout = QVBoxLayout(self.path_choice_frame)
        path_layout.setContentsMargins(0, 0, 0, 0)
        self.rb_simple_swipe = QRadioButton("Usa come swipe semplice")
        self.rb_zone_path = QRadioButton("Usa come percorso tra zone")
        self.rb_group = QButtonGroup(self)
        self.rb_group.addButton(self.rb_simple_swipe)
        self.rb_group.addButton(self.rb_zone_path)
        self.rb_simple_swipe.toggled.connect(self._on_path_radio_toggled)
        path_layout.addWidget(self.rb_simple_swipe)
        path_layout.addWidget(self.rb_zone_path)
        self.path_choice_frame.hide()
        form.addRow("Tipo movimento", self.path_choice_frame)

        self.inp_shortcut = ShortcutInput(parent=self)
        form.addRow("Scorciatoia", self.inp_shortcut)

        self.cmb_builtin = QComboBox()
        for act_key, act_label in BUILTIN_ACTIONS.items():
            self.cmb_builtin.addItem(act_label, act_key)
        self.cmb_builtin.currentIndexChanged.connect(self._on_builtin_changed)
        form.addRow("Azione Anki", self.cmb_builtin)

        self.txt_desc = QLineEdit()
        form.addRow("Descrizione", self.txt_desc)

        self.txt_hud = QLineEdit()
        self.txt_hud.setPlaceholderText("Opzionale")
        form.addRow("Testo HUD", self.txt_hud)

        right_col.addLayout(form)
        right_col.addStretch()

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_cancel = QPushButton("Annulla")
        btn_cancel.clicked.connect(self.reject)
        btn_save = QPushButton("Salva")
        btn_save.setDefault(True)
        btn_save.clicked.connect(self._on_save)
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(btn_save)
        right_col.addLayout(btn_row)

        root.addLayout(right_col, stretch=3)

    def _load_initial_values(self) -> None:
        self.txt_gesture.setText(self.rule_data.get("gesture", "1F_SWIPE_LEFT"))
        self.inp_shortcut.shortcut_str = self.rule_data.get("shortcut", "")
        act = self.rule_data.get("anki_action", "")
        idx = self.cmb_builtin.findData(act)
        if idx >= 0:
            self.cmb_builtin.setCurrentIndex(idx)
        self.txt_desc.setText(self.rule_data.get("description", ""))
        self.txt_hud.setText(self.rule_data.get("hud", ""))

    def _on_frame(self, frame: TouchFrame) -> None:
        self.canvas.update_touches(frame)

    def _on_append_toggled(self, checked: bool) -> None:
        self._append_mode = checked
        self.btn_append.setText("In attesa del secondo gesto..." if checked else "Concatena gesto successivo")

    def _on_preset_selected(self, idx: int) -> None:
        code = self.cmb_preset_gesture.itemData(idx)
        if code:
            if self._append_mode and self.txt_gesture.text().strip():
                self.txt_gesture.setText(f"{self.txt_gesture.text().strip()} + {code}")
                self.btn_append.setChecked(False)
            else:
                self.txt_gesture.setText(code)
            self.path_choice_frame.hide()

    def _on_builtin_changed(self, idx: int) -> None:
        act_key = self.cmb_builtin.itemData(idx)
        if act_key and not self.txt_desc.text().strip():
            self.txt_desc.setText(self.cmb_builtin.currentText())

    def _on_gesture_recorded(self, ev: GestureEvent) -> None:
        if self._append_mode and self.txt_gesture.text().strip():
            combined = f"{self.txt_gesture.text().strip()} + {ev.gesture_id}"
            self.txt_gesture.setText(combined)
            self.btn_append.setChecked(False)
            self.path_choice_frame.hide()
            return

        if ev.alt_path_id and len(ev.zone_sequence) >= 2:
            dx = ev.end_xy[0] - ev.start_xy[0]
            dy = ev.end_xy[1] - ev.start_xy[1]
            if abs(dx) >= abs(dy):
                simple_swipe = "1F_SWIPE_RIGHT" if dx > 0 else "1F_SWIPE_LEFT"
            else:
                simple_swipe = "1F_SWIPE_UP" if dy > 0 else "1F_SWIPE_DOWN"

            self._last_swipe_candidate = simple_swipe
            self._last_path_candidate = ev.alt_path_id

            self.rb_simple_swipe.setText(f"Swipe ({simple_swipe})")
            self.rb_zone_path.setText(f"Percorso ({ev.alt_path_id})")
            self.path_choice_frame.show()

            if len(ev.zone_sequence) >= 3:
                self.rb_zone_path.setChecked(True)
                self.txt_gesture.setText(ev.alt_path_id)
            else:
                self.rb_simple_swipe.setChecked(True)
                self.txt_gesture.setText(simple_swipe)
        else:
            self.path_choice_frame.hide()
            self.txt_gesture.setText(ev.gesture_id)

    def _on_path_radio_toggled(self) -> None:
        if self.rb_zone_path.isChecked() and self._last_path_candidate:
            self.txt_gesture.setText(self._last_path_candidate)
        elif self.rb_simple_swipe.isChecked() and self._last_swipe_candidate:
            self.txt_gesture.setText(self._last_swipe_candidate)

    def _on_save(self) -> None:
        g = self.txt_gesture.text().strip()
        if not g:
            QMessageBox.warning(self, "Gesto mancante", "Specifica un gesto prima di salvare.")
            return

        self.rule_data["gesture"] = g
        self.rule_data["shortcut"] = self.inp_shortcut.shortcut_str
        self.rule_data["anki_action"] = self.cmb_builtin.currentData() or ""
        desc = self.txt_desc.text().strip()
        if not desc:
            if self.rule_data["anki_action"]:
                desc = BUILTIN_ACTIONS.get(self.rule_data["anki_action"], "")
            elif self.rule_data["shortcut"]:
                desc = format_mac_shortcut(self.rule_data["shortcut"])
        self.rule_data["description"] = desc
        self.rule_data["hud"] = self.txt_hud.text().strip()
        self.accept()

    def _cleanup(self) -> None:
        self.engine.recorder_mode = self._prev_recorder_mode
        try:
            self.listener.frame_received.disconnect(self._on_frame)
            self.engine.gesture_committed.disconnect(self._on_gesture_recorded)
        except Exception:
            pass

    def closeEvent(self, event) -> None:
        self._cleanup()
        super().closeEvent(event)

    def reject(self) -> None:
        self._cleanup()
        super().reject()

    def accept(self) -> None:
        self._cleanup()
        super().accept()


class MagicAnkiConfigDialog(QDialog):
    """
    Minimalist, native macOS-styled Settings Dialog for MagicAnki.
    """

    def __init__(
        self,
        config: dict,
        default_config: dict,
        cal_config: CalibrationConfig,
        listener: MagicMouseListener,
        engine: GestureEngine,
        hud: HudOverlay,
        on_save_callback: Callable[[dict], None],
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.setWindowTitle("MagicAnki")
        self.resize(760, 560)

        self.config = copy.deepcopy(config)
        self.default_config = copy.deepcopy(default_config)
        self.cal_config = cal_config
        self.listener = listener
        self.engine = engine
        self.hud = hud
        self.on_save_callback = on_save_callback

        self.current_screen_key = "review"
        self._build_ui()
        self._connect_signals()
        self._refresh_screen_selector()
        self._populate_rules_table()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_tab_commands(), "Comandi")
        self.tabs.addTab(self._build_tab_calibration(), "Calibrazione")
        self.tabs.addTab(self._build_tab_general(), "Generali")
        root.addWidget(self.tabs, stretch=1)

        footer = QHBoxLayout()
        footer.addStretch()

        btn_cancel = QPushButton("Annulla")
        btn_cancel.clicked.connect(self.reject)

        btn_save = QPushButton("Salva")
        btn_save.setDefault(True)
        btn_save.clicked.connect(self._save_and_close)

        footer.addWidget(btn_cancel)
        footer.addWidget(btn_save)
        root.addLayout(footer)

    # =========================================================================
    # TAB 1: Comandi
    # =========================================================================
    def _build_tab_commands(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        top_bar = QHBoxLayout()
        top_bar.addWidget(QLabel("Schermata"))

        self.cmb_screen = QComboBox()
        self.cmb_screen.setMinimumWidth(200)
        self.cmb_screen.currentIndexChanged.connect(self._on_screen_combo_changed)
        top_bar.addWidget(self.cmb_screen)

        self.chk_screen_enabled = QCheckBox("Abilita in questa schermata")
        self.chk_screen_enabled.toggled.connect(self._on_screen_enabled_toggled)
        top_bar.addWidget(self.chk_screen_enabled)

        top_bar.addStretch()

        self.chk_split_qa = QCheckBox("Distingui domanda e risposta")
        self.chk_split_qa.setChecked(self.config.get("split_review_question_answer", False))
        self.chk_split_qa.toggled.connect(self._on_split_qa_toggled)
        top_bar.addWidget(self.chk_split_qa)

        layout.addLayout(top_bar)

        self.tbl_rules = QTableWidget(0, 5)
        self.tbl_rules.setHorizontalHeaderLabels([
            "Attivo",
            "Gesto",
            "Comando",
            "Descrizione",
            "HUD",
        ])
        self.tbl_rules.verticalHeader().setVisible(False)
        self.tbl_rules.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_rules.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tbl_rules.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_rules.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.tbl_rules.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_rules.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl_rules.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl_rules.doubleClicked.connect(lambda _: self._edit_selected_rule())
        layout.addWidget(self.tbl_rules, stretch=1)

        action_bar = QHBoxLayout()
        btn_add = QPushButton("Aggiungi...")
        btn_add.clicked.connect(self._add_new_rule)
        action_bar.addWidget(btn_add)

        btn_edit = QPushButton("Modifica...")
        btn_edit.clicked.connect(self._edit_selected_rule)
        action_bar.addWidget(btn_edit)

        btn_del = QPushButton("Rimuovi")
        btn_del.clicked.connect(self._delete_selected_rule)
        action_bar.addWidget(btn_del)

        action_bar.addStretch()
        layout.addLayout(action_bar)
        return page

    def _refresh_screen_selector(self) -> None:
        self.cmb_screen.blockSignals(True)
        prev_key = self.current_screen_key
        self.cmb_screen.clear()

        if self.config.get("split_review_question_answer", False):
            screens = ["review_question", "review_answer", "browser", "overview", "deckBrowser"]
            if prev_key == "review":
                prev_key = "review_question"
        else:
            screens = ["review", "browser", "overview", "deckBrowser"]
            if prev_key in ("review_question", "review_answer"):
                prev_key = "review"

        for sk in screens:
            self.cmb_screen.addItem(SCREEN_LABELS.get(sk, sk), sk)

        idx = self.cmb_screen.findData(prev_key)
        self.cmb_screen.setCurrentIndex(max(0, idx))
        self.current_screen_key = self.cmb_screen.currentData()
        self.cmb_screen.blockSignals(False)

        enabled_map = self.config.setdefault("enabled_screens", {})
        self.chk_screen_enabled.blockSignals(True)
        self.chk_screen_enabled.setChecked(enabled_map.get(self.current_screen_key, True))
        self.chk_screen_enabled.blockSignals(False)

    def _on_screen_combo_changed(self, _idx: int) -> None:
        self.current_screen_key = self.cmb_screen.currentData()
        enabled_map = self.config.setdefault("enabled_screens", {})
        self.chk_screen_enabled.blockSignals(True)
        self.chk_screen_enabled.setChecked(enabled_map.get(self.current_screen_key, True))
        self.chk_screen_enabled.blockSignals(False)
        self._populate_rules_table()

    def _on_screen_enabled_toggled(self, checked: bool) -> None:
        self.config.setdefault("enabled_screens", {})[self.current_screen_key] = checked

    def _on_split_qa_toggled(self, checked: bool) -> None:
        self.config["split_review_question_answer"] = checked
        self._refresh_screen_selector()
        self._populate_rules_table()

    def _populate_rules_table(self) -> None:
        rules = self.config.setdefault("profiles", {}).setdefault(self.current_screen_key, [])
        self.tbl_rules.setRowCount(len(rules))

        for r, rule in enumerate(rules):
            chk = QCheckBox()
            chk.setChecked(rule.get("enabled", True))
            chk.toggled.connect(lambda val, row=r: self._toggle_rule_enabled(row, val))
            chk_widget = QWidget()
            chk_layout = QHBoxLayout(chk_widget)
            chk_layout.setContentsMargins(0, 0, 0, 0)
            chk_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
            chk_layout.addWidget(chk)
            self.tbl_rules.setCellWidget(r, 0, chk_widget)

            g_id = rule.get("gesture", "")
            g_item = QTableWidgetItem(format_gesture_label(g_id))
            g_item.setToolTip(g_id)
            self.tbl_rules.setItem(r, 1, g_item)

            sc_str = format_mac_shortcut(rule.get("shortcut", ""))
            act_id = rule.get("anki_action", "")
            col2_txt = sc_str if sc_str else BUILTIN_ACTIONS.get(act_id, act_id)
            self.tbl_rules.setItem(r, 2, QTableWidgetItem(col2_txt))
            self.tbl_rules.setItem(r, 3, QTableWidgetItem(rule.get("description", "")))
            self.tbl_rules.setItem(r, 4, QTableWidgetItem(rule.get("hud", "")))

    def _toggle_rule_enabled(self, row: int, val: bool) -> None:
        rules = self.config["profiles"].get(self.current_screen_key, [])
        if 0 <= row < len(rules):
            rules[row]["enabled"] = val

    def _add_new_rule(self) -> None:
        dlg = GestureRecorderDialog(
            config_cal=self.cal_config,
            listener=self.listener,
            engine=self.engine,
            initial_rule=None,
            parent=self,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            rules = self.config.setdefault("profiles", {}).setdefault(self.current_screen_key, [])
            rules.append(dlg.rule_data)
            self._populate_rules_table()

    def _edit_selected_rule(self) -> None:
        row = self.tbl_rules.currentRow()
        rules = self.config.setdefault("profiles", {}).setdefault(self.current_screen_key, [])
        if row < 0 or row >= len(rules):
            return
        dlg = GestureRecorderDialog(
            config_cal=self.cal_config,
            listener=self.listener,
            engine=self.engine,
            initial_rule=rules[row],
            parent=self,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            rules[row] = dlg.rule_data
            self._populate_rules_table()

    def _delete_selected_rule(self) -> None:
        row = self.tbl_rules.currentRow()
        rules = self.config.setdefault("profiles", {}).setdefault(self.current_screen_key, [])
        if 0 <= row < len(rules):
            del rules[row]
            self._populate_rules_table()

    # =========================================================================
    # TAB 2: Calibrazione
    # =========================================================================
    def _build_tab_calibration(self) -> QWidget:
        page = QWidget()
        layout = QHBoxLayout(page)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(24)

        self.bench_canvas = MagicMouseCanvas(
            config=self.cal_config,
            on_physical_click=self.engine.notify_physical_click,
            compact=False,
            parent=self,
        )
        layout.addWidget(self.bench_canvas, stretch=2)

        right_col = QVBoxLayout()
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)

        self.txt_last_gesture = QLineEdit()
        self.txt_last_gesture.setReadOnly(True)
        self.txt_last_gesture.setPlaceholderText("Tocca il Magic Mouse per testare...")
        form.addRow("Ultimo gesto rilevato", self.txt_last_gesture)

        self.txt_last_zone = QLineEdit()
        self.txt_last_zone.setReadOnly(True)
        form.addRow("Zona e coordinate", self.txt_last_zone)

        self._sliders: dict[str, QSlider] = {}
        self._add_cal_slider(
            form,
            "combo_window_ms",
            "Finestra combo (ms)",
            150,
            650,
            self.cal_config.combo_window_ms,
            "ms",
            lambda v: setattr(self.cal_config, "combo_window_ms", v),
        )
        self._add_cal_slider(
            form,
            "tap_max_duration_ms",
            "Durata massima tap (ms)",
            100,
            400,
            self.cal_config.tap_max_duration_ms,
            "ms",
            lambda v: setattr(self.cal_config, "tap_max_duration_ms", v),
        )
        self._add_cal_slider(
            form,
            "swipe_min_distance",
            "Distanza minima swipe (%)",
            6,
            35,
            int(self.cal_config.swipe_min_distance * 100),
            "%",
            lambda v: setattr(self.cal_config, "swipe_min_distance", v / 100.0),
        )
        self._add_cal_slider(
            form,
            "front_y_split",
            "Confine superiore Above Apple (%)",
            38,
            75,
            int(self.cal_config.front_y_split * 100),
            "%",
            lambda v: setattr(self.cal_config, "front_y_split", v / 100.0),
        )
        self._add_cal_slider(
            form,
            "apple_y_split",
            "Confine superiore On Apple (%)",
            12,
            45,
            int(self.cal_config.apple_y_split * 100),
            "%",
            lambda v: setattr(self.cal_config, "apple_y_split", v / 100.0),
        )
        self._add_cal_slider(
            form,
            "left_x_split",
            "Confine sinistro Middle (%)",
            20,
            45,
            int(self.cal_config.left_x_split * 100),
            "%",
            lambda v: setattr(self.cal_config, "left_x_split", v / 100.0),
        )
        self._add_cal_slider(
            form,
            "right_x_split",
            "Confine destro Middle (%)",
            55,
            80,
            int(self.cal_config.right_x_split * 100),
            "%",
            lambda v: setattr(self.cal_config, "right_x_split", v / 100.0),
        )

        right_col.addLayout(form)
        right_col.addStretch()

        btn_row = QHBoxLayout()
        btn_reset_cal = QPushButton("Ripristina valori predefiniti")
        btn_reset_cal.clicked.connect(self._reset_calibration)
        btn_row.addWidget(btn_reset_cal)
        btn_row.addStretch()
        right_col.addLayout(btn_row)

        layout.addLayout(right_col, stretch=3)
        return page

    def _add_cal_slider(
        self,
        form: QFormLayout,
        key: str,
        label: str,
        min_v: int,
        max_v: int,
        init_v: int,
        unit: str,
        setter: Callable[[int], None],
    ) -> None:
        row_widget = QWidget()
        row_layout = QHBoxLayout(row_widget)
        row_layout.setContentsMargins(0, 0, 0, 0)

        sl = QSlider(Qt.Orientation.Horizontal)
        sl.setRange(min_v, max_v)
        sl.setValue(init_v)

        lbl_v = QLabel(f"{init_v} {unit}")
        lbl_v.setMinimumWidth(52)
        lbl_v.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        def _changed(val: int) -> None:
            lbl_v.setText(f"{val} {unit}")
            setter(val)
            self.bench_canvas.update()

        sl.valueChanged.connect(_changed)
        self._sliders[key] = sl

        row_layout.addWidget(sl, stretch=1)
        row_layout.addWidget(lbl_v)
        form.addRow(label, row_widget)

    def _reset_calibration(self) -> None:
        defaults = CalibrationConfig()
        self.cal_config.combo_window_ms = defaults.combo_window_ms
        self.cal_config.tap_max_duration_ms = defaults.tap_max_duration_ms
        self.cal_config.swipe_min_distance = defaults.swipe_min_distance
        self.cal_config.front_y_split = defaults.front_y_split
        self.cal_config.apple_y_split = defaults.apple_y_split
        self.cal_config.left_x_split = defaults.left_x_split
        self.cal_config.right_x_split = defaults.right_x_split

        self._sliders["combo_window_ms"].setValue(defaults.combo_window_ms)
        self._sliders["tap_max_duration_ms"].setValue(defaults.tap_max_duration_ms)
        self._sliders["swipe_min_distance"].setValue(int(defaults.swipe_min_distance * 100))
        self._sliders["front_y_split"].setValue(int(defaults.front_y_split * 100))
        self._sliders["apple_y_split"].setValue(int(defaults.apple_y_split * 100))
        self._sliders["left_x_split"].setValue(int(defaults.left_x_split * 100))
        self._sliders["right_x_split"].setValue(int(defaults.right_x_split * 100))
        self.bench_canvas.update()

    # =========================================================================
    # TAB 3: Generali
    # =========================================================================
    def _build_tab_general(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(10)

        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)

        self.inp_toggle_sc = ShortcutInput(
            initial_shortcut=self.config.get("toggle_shortcut", "Ctrl+Shift+M"),
            parent=self,
        )
        form.addRow("Scorciatoia attiva/pausa", self.inp_toggle_sc)

        self.cmb_hud_pos = QComboBox()
        self.cmb_hud_pos.addItem("In basso", "bottom")
        self.cmb_hud_pos.addItem("Al centro", "center")
        self.cmb_hud_pos.addItem("In alto", "top")
        pos_idx = self.cmb_hud_pos.findData(self.config.get("hud_position", "bottom"))
        self.cmb_hud_pos.setCurrentIndex(max(0, pos_idx))
        form.addRow("Posizione HUD", self.cmb_hud_pos)

        self.spn_hud_dur = QSpinBox()
        self.spn_hud_dur.setRange(300, 3000)
        self.spn_hud_dur.setSingleStep(100)
        self.spn_hud_dur.setSuffix(" ms")
        self.spn_hud_dur.setValue(int(self.config.get("hud_duration_ms", 900)))
        form.addRow("Durata HUD", self.spn_hud_dur)

        self.spn_hud_font_size = QSpinBox()
        self.spn_hud_font_size.setRange(10, 48)
        self.spn_hud_font_size.setSuffix(" pt")
        self.spn_hud_font_size.setValue(int(self.config.get("hud_font_size", 18)))
        form.addRow("Dimensione testo HUD", self.spn_hud_font_size)

        hud_colors_row = QWidget()
        hc_layout = QHBoxLayout(hud_colors_row)
        hc_layout.setContentsMargins(0, 0, 0, 0)
        self.btn_hud_text_color = ColorPickerButton(
            initial_color=self.config.get("hud_text_color", "#ffffff"),
            parent=self,
        )
        self.btn_hud_bg_color = ColorPickerButton(
            initial_color=self.config.get("hud_bg_color", "#202024"),
            parent=self,
        )
        btn_preview_hud = QPushButton("Prova HUD")
        btn_preview_hud.clicked.connect(self._preview_hud)
        hc_layout.addWidget(QLabel("Testo:"))
        hc_layout.addWidget(self.btn_hud_text_color)
        hc_layout.addSpacing(12)
        hc_layout.addWidget(QLabel("Sfondo:"))
        hc_layout.addWidget(self.btn_hud_bg_color)
        hc_layout.addSpacing(12)
        hc_layout.addWidget(btn_preview_hud)
        hc_layout.addStretch()
        form.addRow("Colori HUD", hud_colors_row)

        layout.addLayout(form)
        layout.addSpacing(4)

        self.chk_master_enabled = QCheckBox("Abilita MagicAnki")
        self.chk_master_enabled.setChecked(self.config.get("enabled", True))
        layout.addWidget(self.chk_master_enabled)

        self.chk_intercept_clicks = QCheckBox("Intercetta click fisici del Magic Mouse nelle schermate attive")
        self.chk_intercept_clicks.setChecked(self.config.get("intercept_magic_mouse_clicks", True))
        layout.addWidget(self.chk_intercept_clicks)

        self.chk_block_scroll = QCheckBox("Blocca lo scroll nativo durante gli swipe sul Magic Mouse")
        self.chk_block_scroll.setChecked(self.config.get("block_native_scroll", False))
        layout.addWidget(self.chk_block_scroll)

        self.chk_disable_text = QCheckBox("Disattiva automaticamente in campi di testo, popup ed editor")
        self.chk_disable_text.setChecked(self.config.get("disable_in_text_inputs", True))
        layout.addWidget(self.chk_disable_text)

        self.chk_show_hud = QCheckBox("Mostra notifica HUD quando viene eseguito un gesto")
        self.chk_show_hud.setChecked(self.config.get("show_hud", True))
        layout.addWidget(self.chk_show_hud)

        self.chk_hud_show_bg = QCheckBox("Mostra riquadro di sfondo per l'HUD")
        self.chk_hud_show_bg.setChecked(self.config.get("hud_show_bg", True))
        layout.addWidget(self.chk_hud_show_bg)

        layout.addStretch()

        bak_layout = QHBoxLayout()
        btn_export = QPushButton("Esporta...")
        btn_export.clicked.connect(self._export_json)
        bak_layout.addWidget(btn_export)

        btn_import = QPushButton("Importa...")
        btn_import.clicked.connect(self._import_json)
        bak_layout.addWidget(btn_import)

        btn_reset_all = QPushButton("Ripristina predefiniti")
        btn_reset_all.clicked.connect(self._reset_all_to_default)
        bak_layout.addWidget(btn_reset_all)

        bak_layout.addStretch()
        layout.addLayout(bak_layout)
        return page

    def _preview_hud(self) -> None:
        self.hud.show_message(
            "Sospesa",
            parent_win=self,
            duration_ms=self.spn_hud_dur.value(),
            position=self.cmb_hud_pos.currentData(),
            show_bg=self.chk_hud_show_bg.isChecked(),
            bg_color=self.btn_hud_bg_color.color_hex,
            text_color=self.btn_hud_text_color.color_hex,
            font_size=self.spn_hud_font_size.value(),
        )

    # =========================================================================
    # Signal handlers & Persistence
    # =========================================================================
    def _connect_signals(self) -> None:
        self.listener.frame_received.connect(self._on_live_frame)
        self.engine.gesture_committed.connect(self._on_bench_gesture)

    def _on_live_frame(self, frame: TouchFrame) -> None:
        self.bench_canvas.update_touches(frame)
        active = [t for t in frame.touches if t.state in (3, 4)]
        if active:
            t0 = active[0]
            z = self.cal_config.classify_zone(t0.x, t0.y)
            self.txt_last_zone.setText(f"{z} ({t0.x:.2f}, {t0.y:.2f})")

    def _on_bench_gesture(self, ev: GestureEvent) -> None:
        if ev.alt_path_id and ev.alt_path_id != ev.gesture_id:
            self.txt_last_gesture.setText(f"{ev.gesture_id}  [{ev.alt_path_id}]")
        else:
            self.txt_last_gesture.setText(ev.gesture_id)

    def _export_json(self) -> None:
        self._collect_ui_into_config()
        path, _ = QFileDialog.getSaveFileName(
            self, "Esporta configurazione", "magic_anki_config.json", "JSON (*.json)"
        )
        if path:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(self.config, f, indent=2, ensure_ascii=False)

    def _import_json(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Importa configurazione", "", "JSON (*.json)"
        )
        if path:
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if "profiles" in data:
                    self.config.update(data)
                    if "calibration" in data:
                        self.cal_config = CalibrationConfig.from_dict(data["calibration"])
                    self._refresh_screen_selector()
                    self._populate_rules_table()
            except Exception as err:
                QMessageBox.warning(self, "Errore", f"File non valido:\n{err}")

    def _reset_all_to_default(self) -> None:
        reply = QMessageBox.question(
            self,
            "Ripristina predefiniti",
            "Ripristinare tutte le impostazioni ai valori predefiniti?",
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.config = copy.deepcopy(self.default_config)
            self._reset_calibration()
            self._refresh_screen_selector()
            self._populate_rules_table()

    def _collect_ui_into_config(self) -> None:
        self.config["enabled"] = self.chk_master_enabled.isChecked()
        self.config["toggle_shortcut"] = self.inp_toggle_sc.shortcut_str
        self.config["split_review_question_answer"] = self.chk_split_qa.isChecked()
        self.config["intercept_magic_mouse_clicks"] = self.chk_intercept_clicks.isChecked()
        self.config["block_native_scroll"] = self.chk_block_scroll.isChecked()
        self.config["disable_in_text_inputs"] = self.chk_disable_text.isChecked()
        self.config["show_hud"] = self.chk_show_hud.isChecked()
        self.config["hud_show_bg"] = self.chk_hud_show_bg.isChecked()
        self.config["hud_bg_color"] = self.btn_hud_bg_color.color_hex
        self.config["hud_text_color"] = self.btn_hud_text_color.color_hex
        self.config["hud_font_size"] = self.spn_hud_font_size.value()
        self.config["hud_position"] = self.cmb_hud_pos.currentData()
        self.config["hud_duration_ms"] = self.spn_hud_dur.value()
        self.config["calibration"] = self.cal_config.to_dict()

    def _save_and_close(self) -> None:
        self._collect_ui_into_config()
        self.on_save_callback(self.config)
        self.accept()

    def _disconnect_signals(self) -> None:
        try:
            self.listener.frame_received.disconnect(self._on_live_frame)
            self.engine.gesture_committed.disconnect(self._on_bench_gesture)
        except Exception:
            pass

    def closeEvent(self, event) -> None:
        self._disconnect_signals()
        super().closeEvent(event)

    def reject(self) -> None:
        self._disconnect_signals()
        super().reject()

    def accept(self) -> None:
        self._disconnect_signals()
        super().accept()

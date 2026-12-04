"""
Context-aware screen detection and action/shortcut dispatcher for MagicAnki.
No hidden fallbacks: actions only execute when explicitly valid for the current card state.
"""

from __future__ import annotations

from aqt import mw
from aqt.qt import (
    QAction,
    QApplication,
    QCoreApplication,
    QDialog,
    QKeyEvent,
    QKeySequence,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QShortcut,
    Qt,
    QTextEdit,
)
from aqt.utils import tooltip

SCREEN_LABELS: dict[str, str] = {
    "review": "Ripasso",
    "review_question": "Ripasso (Domanda)",
    "review_answer": "Ripasso (Risposta)",
    "browser": "Browser carte",
    "overview": "Riepilogo mazzo",
    "deckBrowser": "Elenco mazzi",
}

BUILTIN_ACTIONS: dict[str, str] = {
    "": "Nessuna (usa scorciatoia)",
    "flip_or_good": "Mostra risposta / Good",
    "answer_again": "Rispondi Again (1)",
    "answer_hard": "Rispondi Hard (2)",
    "answer_good": "Rispondi Good (3)",
    "answer_easy": "Rispondi Easy (4)",
    "undo": "Annulla (Undo)",
    "redo": "Ripristina (Redo)",
    "suspend_card": "Sospendi carta",
    "suspend_note": "Sospendi nota",
    "bury_card": "Seppellisci carta",
    "bury_note": "Seppellisci nota",
    "flag_red": "Bandierina rossa",
    "flag_orange": "Bandierina arancione",
    "flag_green": "Bandierina verde",
    "flag_blue": "Bandierina blu",
    "flag_clear": "Rimuovi bandierina",
    "sync": "Sincronizza",
    "edit_note": "Modifica nota",
    "replay_audio": "Riproduci audio",
    "toggle_io_masks": "Alterna maschere Image Occlusion",
}


def format_mac_shortcut(seq_str: str) -> str:
    if not seq_str:
        return ""
    s = seq_str.replace("Num+", "")
    s = s.replace("Ctrl+", "⌘").replace("Meta+", "⌃").replace("Alt+", "⌥").replace("Shift+", "⇧")
    s = s.replace("Up", "↑").replace("Down", "↓").replace("Left", "←").replace("Right", "→")
    s = s.replace("Return", "↩").replace("Enter", "↩").replace("Backspace", "⌫").replace("Delete", "⌦")
    return s


def is_text_input_focused() -> bool:
    if mw is None or mw.app is None:
        return False
    focus_obj = mw.app.focusWidget()
    if focus_obj is None:
        return False
    if isinstance(focus_obj, (QLineEdit, QTextEdit, QPlainTextEdit)):
        return True
    cls_name = focus_obj.__class__.__name__.lower()
    if "lineedit" in cls_name or "textedit" in cls_name or "editor" in cls_name:
        return True
    return False


def get_active_screen_id(config: dict) -> str | None:
    if not config.get("enabled", True):
        return None
    if mw is None or mw.app is None:
        return None

    if QApplication.activePopupWidget() is not None or QApplication.activeModalWidget() is not None:
        return None

    active_win = QApplication.activeWindow()
    if active_win is None:
        return None

    win_cls = active_win.__class__.__name__
    win_obj = active_win.objectName()

    is_main_window = (active_win is mw) or (win_obj == "MainWindow")
    is_browser = (win_cls == "Browser") or ("Browser" in win_cls and win_obj == "Dialog")

    if not is_main_window and not is_browser:
        return None

    if isinstance(active_win, (QDialog, QMenu)) and not is_browser:
        return None

    if config.get("disable_in_text_inputs", True) and is_text_input_focused():
        return None

    enabled_screens = config.get("enabled_screens", {})

    if is_browser:
        if not enabled_screens.get("browser", True):
            return None
        return "browser"

    state = mw.state
    if state == "review":
        if not enabled_screens.get("review", True):
            return None
        if config.get("split_review_question_answer", False):
            rev_state = getattr(mw.reviewer, "state", "question")
            if rev_state == "answer":
                return "review_answer" if enabled_screens.get("review_answer", True) else None
            else:
                return "review_question" if enabled_screens.get("review_question", True) else None
        return "review"

    elif state == "overview":
        return "overview" if enabled_screens.get("overview", True) else None

    elif state == "deckBrowser":
        return "deckBrowser" if enabled_screens.get("deckBrowser", True) else None

    return None


def execute_rule(rule: dict, screen_id: str) -> bool:
    if mw is None:
        return False

    anki_action = rule.get("anki_action", "")
    shortcut_str = rule.get("shortcut", "").strip()

    if anki_action:
        return _run_builtin_action(anki_action, screen_id)

    if shortcut_str:
        return _dispatch_shortcut(shortcut_str, screen_id)

    return False


def _run_builtin_action(action_id: str, screen_id: str) -> bool:
    if mw is None:
        return False

    try:
        if action_id == "undo":
            if mw.undo_actions_info().can_undo:
                mw.undo()
                return True
            tooltip("Nulla da annullare")
            return False

        if action_id == "redo":
            if mw.undo_actions_info().can_redo:
                mw.redo()
                return True
            return False

        if action_id == "sync":
            mw.onSync()
            return True

        if screen_id in ("review", "review_question", "review_answer") and mw.state == "review":
            rev = mw.reviewer
            if action_id == "flip_or_good":
                rev.onEnterKey()
                return True
            # Answer buttons (1..4) must ONLY answer when the answer side is shown!
            # When on the question side, pressing 1..4 in Anki does nothing.
            if action_id == "answer_again":
                if rev.state == "answer":
                    rev._answerCard(1)
                    return True
                return False
            if action_id == "answer_hard":
                if rev.state == "answer":
                    rev._answerCard(2)
                    return True
                return False
            if action_id == "answer_good":
                if rev.state == "answer":
                    rev._answerCard(3)
                    return True
                return False
            if action_id == "answer_easy":
                if rev.state == "answer":
                    rev._answerCard(4)
                    return True
                return False
            if action_id == "suspend_card":
                rev.suspend_current_card()
                return True
            if action_id == "suspend_note":
                rev.suspend_current_note()
                return True
            if action_id == "bury_card":
                rev.bury_current_card()
                return True
            if action_id == "bury_note":
                rev.bury_current_note()
                return True
            if action_id in ("flag_red", "flag_orange", "flag_green", "flag_blue", "flag_clear"):
                flag_map = {
                    "flag_clear": 0,
                    "flag_red": 1,
                    "flag_orange": 2,
                    "flag_green": 3,
                    "flag_blue": 4,
                }
                rev.set_flag_on_current_card(flag_map[action_id])
                return True
            if action_id == "edit_note":
                mw.onEditCurrent()
                return True
            if action_id == "replay_audio":
                rev.replayAudio()
                return True
            if action_id == "toggle_io_masks":
                mw.web.eval("if (typeof toggle === 'function') toggle();")
                return True
    except Exception:
        return False

    return False


def _dispatch_shortcut(shortcut_str: str, screen_id: str) -> bool:
    if mw is None or mw.app is None:
        return False

    active_win = QApplication.activeWindow() or mw

    if screen_id in ("review", "review_question", "review_answer") and mw.state == "review":
        norm = shortcut_str.lower().replace(" ", "")
        if norm in ("space", "return", "enter"):
            mw.reviewer.onEnterKey()
            return True
        if norm in ("1", "2", "3", "4"):
            # Strictly only answer when the answer is currently shown!
            if mw.reviewer.state == "answer":
                mw.reviewer._answerCard(int(norm))
                return True
            return False
        if norm in ("shift+1", "!"):
            mw.reviewer.suspend_current_card()
            return True
        if norm in ("shift+2", "@"):
            mw.reviewer.suspend_current_note()
            return True
        if norm == "-":
            mw.reviewer.bury_current_card()
            return True
        if norm == "=":
            mw.reviewer.bury_current_note()
            return True
        if norm == "ctrl+z":
            if mw.undo_actions_info().can_undo:
                mw.undo()
                return True
            return False
        if norm == "y":
            mw.onSync()
            return True

    if screen_id == "browser":
        norm = shortcut_str.lower().replace(" ", "").replace("num+", "")
        if norm in ("up", "down") and hasattr(active_win, "form") and hasattr(active_win.form, "tableView"):
            table = active_win.form.tableView
            table.setFocus()
            key = Qt.Key.Key_Up if norm == "up" else Qt.Key.Key_Down
            QCoreApplication.sendEvent(table, QKeyEvent(QKeyEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier))
            QCoreApplication.sendEvent(table, QKeyEvent(QKeyEvent.Type.KeyRelease, key, Qt.KeyboardModifier.NoModifier))
            return True
        if norm == "ctrl+j" and hasattr(active_win, "onToggleSuspend"):
            active_win.onToggleSuspend()
            return True

    seq = QKeySequence(shortcut_str.replace("Num+", ""))
    if seq.isEmpty():
        return False

    for action in active_win.findChildren(QAction):
        if action.isEnabled() and not action.shortcut().isEmpty():
            if action.shortcut().matches(seq) == QKeySequence.SequenceMatch.ExactMatch:
                action.trigger()
                return True

    for sc in active_win.findChildren(QShortcut):
        if sc.isEnabled() and not sc.key().isEmpty():
            if sc.key().matches(seq) == QKeySequence.SequenceMatch.ExactMatch:
                sc.activated.emit()
                return True

    target = mw.app.focusObject() or active_win
    try:
        comb = seq[0]
        key = comb.key()
        mods = comb.keyboardModifiers()
    except Exception:
        return False

    QCoreApplication.sendEvent(target, QKeyEvent(QKeyEvent.Type.KeyPress, key, mods))
    QCoreApplication.sendEvent(target, QKeyEvent(QKeyEvent.Type.KeyRelease, key, mods))
    return True

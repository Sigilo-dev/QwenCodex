from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import QApplication, QMessageBox

import ChatWindow as ui
from Workspace import MODEL, Workspace


def app_instance():
    return QApplication.instance() or QApplication([])


def test_composer_enter_sends_and_control_enter_adds_a_line():
    app_instance()
    composer = ui.Composer()
    composer.setPlainText("first line")
    cursor = composer.textCursor()
    cursor.movePosition(cursor.MoveOperation.End)
    composer.setTextCursor(cursor)
    spy = QSignalSpy(composer.send_requested)

    composer.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier))
    assert spy.count() == 1
    assert composer.toPlainText() == "first line"

    composer.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier))
    assert composer.toPlainText() == "first line\n"


def test_task_activity_is_above_the_assistant_reply_and_muted():
    app_instance()
    message = ui.MessageWidget("assistant", "Qwen is responding…")
    layout = message.layout()
    assert layout.indexOf(message.activity) < layout.indexOf(message.browser)
    assert "#taskActivity { color: #969696;" in ui.ChatWindow._load_styles()


def test_interface_icons_are_local_lucide_svgs():
    app_instance()
    icons = (
        "arrow-left", "arrow-right", "panel-left", "square-pen", "folder",
        "history", "list-checks", "sliders-horizontal", "notebook-text", "shield",
        "shield-check", "circle-check", "check", "arrow-up", "plus", "square",
        "minus", "maximize", "copy", "x", "chevron-down", "chevron-right",
    )
    for name in icons:
        assert not ui.line_icon(name).isNull(), name
    assert ui.line_icon("../QwenCodex").isNull()


def test_tooltips_and_project_memory_use_floating_dark_style():
    app_instance()
    dialog = ui.ProjectMemoryDialog("Saved notes")
    assert dialog.windowFlags() & Qt.WindowType.FramelessWindowHint
    assert dialog.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    assert dialog.editor.toPlainText() == "Saved notes"
    styles = ui.ChatWindow._load_styles()
    assert "QToolTip {\n    color: #f1f1f1;\n    background-color: #303030;" in styles
    assert "QDialog#floatingMemoryDialog { background: transparent; border: 0; }" in styles
    assert "QFrame#floatingDialogSurface { background: #252525; border: 1px solid #424242; border-radius: 14px; }" in styles
    assert "QListWidget::item { color: #f1f1f1;" in styles
    dialog.close()


def test_window_uses_codex_brand_chat_only_sidebar_and_status_dots(tmp_path, monkeypatch):
    app_instance()
    store = Workspace(tmp_path / "LocalWorkspace")
    monkeypatch.setattr(ui, "Workspace", lambda: store)
    monkeypatch.setattr(ui.ChatWindow, "_check_status", lambda self: None)
    window = ui.ChatWindow()

    assert window.windowTitle() == "Qwen Codex"
    assert not window.windowIcon().isNull()
    assert window.windowFlags() & Qt.WindowType.FramelessWindowHint
    assert not hasattr(window, "projects_list")
    assert window.new_chat_button.text() == "New Chat"
    assert window.header_new_chat_button.toolTip() == "New Chat (Ctrl+N)"
    assert not window.minimize_button.icon().isNull()
    assert window.close_window_button.objectName() == "windowCloseButton"
    assert "QToolButton#windowCloseButton {\n    background: transparent;\n    border: 0;" in ui.ChatWindow._load_styles()
    assert window.versions_button.text() == "Versions"
    assert window.tasks_button.text() == "Plan by blocks"
    assert window.settings_button.text() == "Context settings"
    assert "QToolTip {" in QApplication.instance().styleSheet()
    assert not hasattr(window, "undo_button")
    assert set(window.access_options) == {"ask", "auto", "full"}
    assert window.access_options["ask"].isChecked()
    assert window.resize_grip is not None

    window.sidebar_button.click()
    assert not window.sidebar_visible
    assert window.sidebar.isHidden()
    window.sidebar_button.click()
    assert window.sidebar_visible
    assert not window.sidebar.isHidden()

    window._update_status(False, [])
    assert window.status_label.objectName() == "statusOffline"
    assert "not ready" in window.status_label.toolTip()
    window._update_status(True, [])
    assert window.status_label.objectName() == "statusWarning"
    assert MODEL in window.status_label.toolTip()
    window._update_status(True, [MODEL])
    assert window.status_label.objectName() == "statusOnline"
    assert "ready" in window.status_label.toolTip()
    window.close()


def test_right_click_delete_removes_chat_and_task_notes(tmp_path, monkeypatch):
    app_instance()
    store = Workspace(tmp_path / "LocalWorkspace")
    chat = store.new_chat(str(store.projects_dir))
    chat["messages"] = [{"role": "user", "content": "Keep this only until deletion."}]
    store.save_chat(chat)
    task_folder = store.chats_dir / chat["id"] / "Tasks" / ("a" * 32)
    task_folder.mkdir(parents=True)
    (task_folder / "Task.md").write_text("task", encoding="utf-8")
    monkeypatch.setattr(ui, "Workspace", lambda: store)
    monkeypatch.setattr(ui.ChatWindow, "_check_status", lambda self: None)
    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.Yes)
    window = ui.ChatWindow()
    window._load_chat(chat["id"])

    window._delete_chat(chat["id"])

    assert not (store.chats_dir / f"{chat['id']}.json").exists()
    assert not (store.chats_dir / chat["id"]).exists()
    assert window.chat["id"] != chat["id"]
    assert not window.conversation
    window.close()


def test_workspace_delete_rejects_invalid_chat_id(tmp_path):
    store = Workspace(tmp_path / "LocalWorkspace")
    try:
        store.delete_chat("../outside")
    except ValueError as exc:
        assert "Invalid chat identifier" in str(exc)
    else:
        raise AssertionError("An invalid chat id must be rejected")

import os
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QPlainTextEdit

import ChatWindow as ui
from ChangeHistory import ChangeHistory
from FileOperations import FileOperations
from Workspace import Workspace


def test_apply_thread_delivers_real_paths_through_queued_qt_signal(tmp_path):
    app = QApplication.instance() or QApplication([])
    root = tmp_path / "repo con espacios"
    root.mkdir()
    paths = [root / "uno.py", root / "módulo.ts"]
    for path in paths:
        path.write_text("Old()\n", encoding="utf-8")
    files = FileOperations()
    files.set_working_root(root)
    history = ChangeHistory(tmp_path / "versions")
    plan = files.prepare_changes([{"operation": "replace_all", "path": str(root),
                                   "old_text": "Old", "new_text": "New"}])
    worker = ui.ApplyChangesWorker(files, plan, history)
    received, errors = [], []
    worker.completed.connect(received.append, Qt.ConnectionType.QueuedConnection)
    worker.failed.connect(errors.append, Qt.ConnectionType.QueuedConnection)
    worker.start()
    deadline = time.monotonic() + 5
    while worker.isRunning() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.005)
    assert worker.wait(1000)
    app.processEvents()
    assert not errors
    assert len(received) == 1 and set(received[0]) == {str(path) for path in paths}
    assert len(history.entries[-1]["before"]) == len(history.entries[-1]["after"]) == 2
    assert all(path.read_text() == "New()\n" for path in paths)


def test_unified_diff_has_no_extra_blank_lines_and_marks_missing_newline(tmp_path):
    path = tmp_path / "module.py"
    diff = FileOperations._make_diffs({path: b"old\nkeep\n"}, {path: b"new\nkeep\n"})[path]
    assert diff.splitlines()[2:] == ["@@ -1,2 +1,2 @@", "-old", "+new", " keep"]
    diff = FileOperations._make_diffs({path: b"old"}, {path: b"new\n"})[path]
    assert "-old\n\\ No newline at end of file\n+new\n" in diff


def test_diff_file_selection_resets_scroll_and_wraps_long_lines(tmp_path):
    app = QApplication.instance() or QApplication([])
    paths = [tmp_path / "one.md", tmp_path / "two.md"]
    for path in paths:
        path.write_text(("Old " * 140 + "\n") * 100, encoding="utf-8")
    files = FileOperations()
    files.set_working_root(tmp_path)
    plan = files.prepare_changes([{"operation": "replace_all", "path": str(tmp_path),
                                   "old_text": "Old", "new_text": "New"}])
    dialog = ui.DiffPreviewPanel(plan)
    dialog.resize(800, 600)
    dialog.show()
    app.processEvents()
    assert dialog.diff.lineWrapMode() == QPlainTextEdit.LineWrapMode.WidgetWidth
    assert dialog.diff.horizontalScrollBar().maximum() == 0
    dialog.diff.verticalScrollBar().setValue(dialog.diff.verticalScrollBar().maximum())
    dialog.file_selector.setCurrentIndex(2)
    app.processEvents()
    assert str(paths[1]) in dialog.diff.toPlainText()
    assert str(paths[0]) not in dialog.diff.toPlainText()
    assert dialog.diff.verticalScrollBar().value() == 0
    assert dialog.diff.textCursor().position() == 0
    dialog.wrap_check.setChecked(False)
    app.processEvents()
    assert dialog.diff.horizontalScrollBar().maximum() > 0
    dialog.close()


def test_result_never_claims_success_with_empty_path_list(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    store = Workspace(tmp_path / "LocalWorkspace")
    monkeypatch.setattr(ui, "Workspace", lambda: store)
    monkeypatch.setattr(ui.ChatWindow, "_check_status", lambda self: None)
    window = ui.ChatWindow()
    window.current_message = window._add_message("assistant", "Aplicando…")
    window._changes_applied([])
    assert "Changes applied" not in window.current_message.browser.toPlainText()
    assert "Result needs verification" in window.current_message.browser.toPlainText()
    window.close()
    app.processEvents()


def test_inline_review_waits_keeps_external_grant_and_restores_saved_diff(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    store = Workspace(tmp_path / "LocalWorkspace")
    monkeypatch.setattr(ui, "Workspace", lambda: store)
    monkeypatch.setattr(ui.ChatWindow, "_check_status", lambda self: None)
    window = ui.ChatWindow()
    root = tmp_path / "external"
    root.mkdir()
    path = root / "module.py"
    path.write_bytes(b"Old()\n")
    window.files.authorize_root(root)
    operations = [{"operation": "replace_all", "path": str(root), "old_text": "Old", "new_text": "New"}]
    plan = window.files.prepare_changes(operations)
    window._add_message("user", "Renombra Old por New")
    window.current_message = window._add_message("assistant", "Propuesta")
    window._complete({"kind": "proposal", "changes": operations, "_plan": plan})
    panel = window.current_message.preview
    assert window._pending_change and window._busy()
    assert not panel.isWindow() and panel.parentWidget() is window.current_message
    assert path.read_bytes() == b"Old()\n" and not window.history.entries
    window._worker_finished()
    assert window.files.require_authorized(path) == path
    assert window._processing  # Worker exit cannot unlock a pending review.
    panel.apply_button.click()
    panel.apply_button.click()
    deadline = time.monotonic() + 5
    while window._busy() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.005)
    assert not window._busy()
    assert path.read_bytes() == b"New()\n" and len(window.history.entries) == 1
    assert "Actualicé" in window.current_message.text and str(path) in window.current_message.text
    chat_id = window.chat["id"]
    messages = store.load_chat(chat_id)["messages"]
    assert messages[-1]["version_id"] == window.history.entries[-1]["id"]
    window._load_chat(chat_id)
    buttons = [button for button in window.findChildren(ui.QPushButton) if button.text() == "View saved changes"]
    assert len(buttons) == 1
    buttons[0].click()
    previews = window.findChildren(ui.DiffPreviewPanel)
    assert any("-Old()" in panel.diff.toPlainText() and "+New()" in panel.diff.toPlainText() for panel in previews)
    assert not any(panel.buttons.isEnabled() for panel in previews)
    window.close()
    app.processEvents()


def test_inline_cancel_and_changed_file_never_write_without_valid_approval(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    store = Workspace(tmp_path / "LocalWorkspace")
    monkeypatch.setattr(ui, "Workspace", lambda: store)
    monkeypatch.setattr(ui.ChatWindow, "_check_status", lambda self: None)
    window = ui.ChatWindow()
    path = store.projects_dir / "module.py"
    path.write_bytes(b"Old()\n")
    operations = [{"operation": "replace", "path": str(path), "old_text": "Old", "new_text": "New"}]
    def preview():
        window.current_message = window._add_message("assistant", "Propuesta")
        window._complete({"kind": "proposal", "changes": operations})
        return window.current_message.preview
    panel = preview()
    canceled_panel = panel
    panel.cancel_button.click()
    window._resolve_change_preview(True)  # A stale callback cannot approve a canceled plan.
    assert path.read_bytes() == b"Old()\n" and not window.history.entries
    panel = preview()
    canceled_panel.accepted.emit()
    assert window._pending_change and path.read_bytes() == b"Old()\n"
    path.write_bytes(b"External edit\n")
    panel.apply_button.click()
    deadline = time.monotonic() + 5
    while window._busy() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.005)
    assert path.read_bytes() == b"External edit\n" and not window.history.entries
    assert "Changes were not completed" in window.current_message.text
    window.close()
    app.processEvents()


def test_allowed_automatic_change_also_has_an_inline_diff(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    store = Workspace(tmp_path / "LocalWorkspace")
    monkeypatch.setattr(ui, "Workspace", lambda: store)
    monkeypatch.setattr(ui.ChatWindow, "_check_status", lambda self: None)
    window = ui.ChatWindow()
    window.access_mode = "full"
    path = store.projects_dir / "module.py"
    path.write_bytes(b"Old()\n")
    window.current_message = window._add_message("assistant", "Propuesta")
    window._complete({"kind": "proposal", "changes": [{"operation": "replace", "path": str(path),
                                                        "old_text": "Old", "new_text": "New"}]})
    assert not window._pending_change
    deadline = time.monotonic() + 5
    while window._busy() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.005)
    assert not window._busy() and path.read_bytes() == b"New()\n"
    panel = window.current_message.preview
    assert not panel._diff_loaded  # Large automatic changes must not render until expanded.
    panel.toggle.setChecked(True)
    assert panel is not None and not panel.isWindow()
    assert not panel.buttons.isEnabled() and "-Old()" in panel.diff.toPlainText()
    window.close()
    app.processEvents()

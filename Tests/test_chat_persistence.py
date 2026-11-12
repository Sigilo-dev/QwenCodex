import os
import time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

import ChatWindow as ui
from Workspace import Workspace


def test_switching_chats_restores_messages_draft_and_project(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    store = Workspace(tmp_path / "LocalWorkspace")
    monkeypatch.setattr(ui, "Workspace", lambda: store)
    monkeypatch.setattr(ui.ChatWindow, "_check_status", lambda self: None)
    window = ui.ChatWindow()
    window._add_message("user", "Primera tarea")
    window._add_message("assistant", "Primera respuesta")
    window.composer.setPlainText("Borrador sin enviar")
    window._remember("unused")
    first = window.chat["id"]
    window.new_chat()
    window._add_message("user", "Segunda tarea")
    window._remember("unused")
    second = window.chat["id"]
    window._load_chat(first)
    assert [item["content"] for item in window.conversation] == ["Primera tarea", "Primera respuesta"]
    assert window.composer.toPlainText() == "Borrador sin enviar"
    assert window.files.working_root == store.projects_dir
    assert Workspace(store.root).load_chat(second)["messages"][0]["content"] == "Segunda tarea"
    assert list(store.projects_dir.iterdir()) == []
    window.close()
    app.processEvents()


def test_declining_a_task_path_revokes_partial_authorizations(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    store = Workspace(tmp_path / "LocalWorkspace")
    monkeypatch.setattr(ui, "Workspace", lambda: store)
    monkeypatch.setattr(ui.ChatWindow, "_check_status", lambda self: None)
    window = ui.ChatWindow()
    one, two = tmp_path / "one", tmp_path / "two"
    one.mkdir()
    two.mkdir()
    answers = iter([ui.QMessageBox.StandardButton.Yes, ui.QMessageBox.StandardButton.No])
    monkeypatch.setattr(ui.QMessageBox, "question", lambda *args, **kwargs: next(answers))
    previous = list(window.files.authorized_roots)
    assert not window._authorize_prompt_paths([str(one), str(two)])
    assert window.files.authorized_roots == previous
    window.close()
    app.processEvents()


def test_ui_runs_two_checkpointed_blocks_and_resumes_after_undo(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    store = Workspace(tmp_path / "LocalWorkspace")
    path = store.projects_dir / "module.py"
    path.write_text("def One():\n    return Two()\n\ndef Two():\n    return True\n")
    monkeypatch.setattr(ui, "Workspace", lambda: store)
    monkeypatch.setattr(ui.ChatWindow, "_check_status", lambda self: None)

    class Client:
        def chat(self, *args, **kwargs):
            if "summary" in kwargs["schema"]["properties"]:
                return {"summary": "Usos revisados", "uncertainties": []}
            return {"kind": "proposal", "message": "Dos renombrados", "changes": [
                {"operation": "replace_all", "path": str(store.projects_dir), "old_text": "One", "new_text": "NewOne", "whole_word": True},
                {"operation": "replace_all", "path": str(store.projects_dir), "old_text": "Two", "new_text": "NewTwo", "whole_word": True},
            ]}

    from PySide6.QtCore import QTimer
    reviews = []
    original_preview = ui.ChatWindow._show_change_preview
    def approve_inline(self, plan, ledger):
        original_preview(self, plan, ledger)
        assert self.current_message.preview.parentWidget() is self.current_message
        assert not self.current_message.preview.isWindow()
        reviews.append(plan)
        QTimer.singleShot(0, self.current_message.preview.apply_button.click)
    monkeypatch.setattr(ui.ChatWindow, "_show_change_preview", approve_inline)
    window = ui.ChatWindow()
    window.client = Client()
    window.composer.setPlainText("Renombra One por NewOne y Two por NewTwo y todas sus referencias.")
    window.send_prompt()
    def finish():
        deadline = time.monotonic() + 8
        while window._busy() and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)
        app.processEvents()
        assert not window._busy()
    finish()
    assert window.active_task.state["status"] == "completed"
    assert all(unit["status"] == "verified" for unit in window.active_task.state["units"])
    assert "NewOne" in path.read_text() and "NewTwo" in path.read_text()
    assert len(reviews) == 2
    applied_messages = [item for item in window.chat["messages"] if "**Completed**" in item["content"]]
    assert len(applied_messages) == 1
    assert "Updated 1 files" in applied_messages[0]["content"] and str(path) in applied_messages[0]["content"]
    assert len(applied_messages[0]["version_ids"]) == 2
    window.undo_last()
    assert window.active_task.state["status"] == "paused"
    window._resume_task()
    finish()
    assert window.active_task.state["status"] == "completed"
    assert len(reviews) == 4  # Undo recovered both blocks; resume reviews both again.
    window.close()
    app.processEvents()


def test_missing_task_checkpoint_never_erases_chat_messages(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    store = Workspace(tmp_path / "LocalWorkspace")
    chat = store.new_chat(str(store.projects_dir))
    chat["messages"] = [{"role": "user", "content": "Conservar este mensaje"}]
    chat["active_task_id"] = "0" * 32
    store.save_chat(chat)
    monkeypatch.setattr(ui, "Workspace", lambda: store)
    monkeypatch.setattr(ui.ChatWindow, "_check_status", lambda self: None)
    window = ui.ChatWindow()
    window._load_chat(chat["id"])
    assert window.conversation[0]["content"] == "Conservar este mensaje"
    assert window.active_task is None and window.chat["task_error"]
    window._save_chat()
    assert store.load_chat(chat["id"])["messages"][0]["content"] == "Conservar este mensaje"
    window.close()
    app.processEvents()

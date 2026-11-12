import os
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

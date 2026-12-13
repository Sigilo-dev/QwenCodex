from __future__ import annotations

import time
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication
from Overlays import MessageBox as QMessageBox
from PySide6.QtCore import QThread

import ChatWindow as ui
from FileOperations import FileAccessError
from Workspace import Workspace


def window_fixture(tmp_path, monkeypatch, mode):
    app = QApplication.instance() or QApplication([])
    store = Workspace(tmp_path / "LocalWorkspace")
    monkeypatch.setattr(ui, "Workspace", lambda: store)
    monkeypatch.setattr(ui.ChatWindow, "_check_status", lambda self: None)
    window = ui.ChatWindow()
    window._set_access_mode(mode)
    root = tmp_path / "Washer Repos" / "pretext"
    root.mkdir(parents=True)
    window.files.set_working_root(root)
    window.files.task_scopes = (root,)
    return app, window, root


@pytest.mark.parametrize("mode", ["ask", "auto"])
def test_other_modes_ask_for_new_paths_and_continue_after_permission(tmp_path, monkeypatch, mode):
    app, window, root = window_fixture(tmp_path, monkeypatch, mode)
    destination = root.parent / "BendTextFlow" / "new.py"
    destination.parent.mkdir()
    requests = []
    monkeypatch.setattr(QMessageBox, "question", lambda *args: requests.append(args[2]) or QMessageBox.StandardButton.Yes)
    plan = window.files.prepare_changes([{"operation": "create", "path": str(destination), "new_text": "value = 1\n"}])
    assert len(requests) == 1 and str(destination) in requests[0]
    assert destination in window.files.task_scopes and destination in plan.after
    window.files.apply_changes(plan, window.history)
    assert destination.read_text() == "value = 1\n"
    window.close()


def test_denied_access_does_not_read_or_write_and_passive_check_never_prompts(tmp_path, monkeypatch):
    app, window, root = window_fixture(tmp_path, monkeypatch, "ask")
    outside = root.parent / "other.txt"
    outside.write_text("private")
    calls = []
    monkeypatch.setattr(QMessageBox, "question", lambda *args: calls.append(1) or QMessageBox.StandardButton.No)
    assert not window.files.is_authorized(outside) and not calls
    with pytest.raises(FileAccessError, match="declined"):
        window.files.read_bytes(outside)
    assert len(calls) == 1 and not window.history.entries
    assert outside.read_text() == "private"
    window.close()


def test_full_access_authorizes_new_destinations_without_dialogs(tmp_path, monkeypatch):
    app, window, root = window_fixture(tmp_path, monkeypatch, "full")
    destination = root.parent / "new.py"
    monkeypatch.setattr(QMessageBox, "question", lambda *args: pytest.fail("Full access must not ask for a folder grant"))
    plan = window.files.prepare_changes([{"operation": "create", "path": str(destination), "new_text": "value = 1\n"}])
    window.files.apply_changes(plan, window.history)
    assert destination.exists()
    window.close()


def test_full_access_working_repository_rename_updates_chat_and_undo_preserves_git(tmp_path, monkeypatch):
    app, window, root = window_fixture(tmp_path, monkeypatch, "full")
    (root / ".git").mkdir()
    (root / ".git" / "config").write_bytes(b"[core]\r\n")
    (root / "code.py").write_bytes(b"\xef\xbb\xbfvalue = 1\r\n")
    destination = root.parent / "BendTextFlow"
    monkeypatch.setattr(QMessageBox, "question", lambda *args: pytest.fail("Full access must authorize the move automatically"))
    class Client:
        def chat(self, *args, **kwargs):
            return {"kind": "proposal", "message": "Rename working folder", "changes": [{"operation": "move_directory", "path": str(root), "destination": str(destination)}]}
    window.client = Client()
    window.composer.setPlainText(f'Rename this folder "{root}" to BendTextFlow.')
    window.send_prompt()
    deadline = time.monotonic() + 12
    while window._busy() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.005)
    assert not window._busy()
    assert not root.exists() and (destination / ".git" / "config").read_bytes() == b"[core]\r\n"
    assert window.files.working_root == destination and window.chat["project"] == str(destination)
    assert window.history.entries[0]["state"] == "applied"
    window.undo_last()
    assert root.is_dir() and not destination.exists()
    assert window.files.working_root == root and window.chat["project"] == str(root)
    assert (root / "code.py").read_bytes() == b"\xef\xbb\xbfvalue = 1\r\n"
    window.close()


@pytest.mark.parametrize("already_authorized", [False, True])
def test_background_proposal_pauses_for_ui_approval_and_resumes_same_request(tmp_path, monkeypatch, already_authorized):
    app, window, root = window_fixture(tmp_path, monkeypatch, "ask")
    destination = root.parent / "BendTextFlow.py"
    if already_authorized:
        window.files.authorize_root(root.parent)
    approvals = []
    def approve(*args):
        assert QThread.currentThread() == window.thread()
        approvals.append(args[2])
        return QMessageBox.StandardButton.Yes
    monkeypatch.setattr(QMessageBox, "question", approve)
    class Client:
        calls = 0
        def chat(self, *args, **kwargs):
            self.calls += 1
            return {"kind": "proposal", "message": "Create file", "changes": [{"operation": "create", "path": str(destination), "new_text": "value = 1\n"}]}
    client = Client()
    worker = ui.ProjectTaskWorker(client, window.files, "Create the requested file", [str(root)], [], "local", 8192)
    results, errors = [], []
    worker.completed.connect(results.append)
    worker.failed.connect(errors.append)
    worker.start()
    deadline = time.monotonic() + 10
    while (worker.isRunning() or not (results or errors)) and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.005)
    assert worker.wait(1000) and not errors
    assert client.calls == 1 and len(approvals) == 1
    assert destination in results[0]["_plan"].after
    assert not destination.exists()  # Ask still presents the existing diff before a write.
    window.close()

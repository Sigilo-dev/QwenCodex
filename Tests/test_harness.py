import os
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

import ChatWindow as ui
import GitHubClone as gh
from ChangeHistory import ChangeHistory
from FileOperations import FileOperations, FileAccessError
from Harness import InspectionGuard, describe_path
from Workspace import Workspace


@pytest.mark.parametrize("directory", [True, False])
def test_copy_binary_data_preview_undo_and_conflict(tmp_path, directory):
    files = FileOperations()
    files.set_working_root(tmp_path)
    history = ChangeHistory(tmp_path / "history")
    src, dst = tmp_path / "source", tmp_path / "new copy"
    if directory:
        (src / "nested").mkdir(parents=True)
    relative = Path("nested/image.bin")
    original = src / relative if directory else src
    target = dst / relative if directory else dst
    original.write_bytes(b"\xff\x00")
    request = [{"operation": "copy", "path": str(src), "destination": str(dst)}]
    plan = files.prepare_changes(request)
    assert not dst.exists()
    original.write_bytes(b"changed")
    with pytest.raises(FileAccessError):
        files.apply_changes(plan, history)
    original.write_bytes(b"\xff\x00")
    files.apply_changes(plan, history)
    assert target.read_bytes() == original.read_bytes()
    with pytest.raises(FileAccessError):
        files.prepare_changes(request)
    target.write_bytes(b"external")
    with pytest.raises((RuntimeError, FileAccessError)):
        files.undo(history)
    assert target.read_bytes() == b"external"
    target.write_bytes(original.read_bytes())
    files.undo(history)
    assert not dst.exists() and original.exists()


def test_no_recursive_copy_or_private_paths(tmp_path):
    files = FileOperations()
    files.set_working_root(tmp_path)
    src = tmp_path / "folder"
    src.mkdir()
    (src / ".git").mkdir()
    for destination in (src / "copy", tmp_path / "copy", tmp_path.parent / "outside"):
        with pytest.raises(FileAccessError):
            files.prepare_changes([dict(operation="copy", path=str(src), destination=str(destination))])
    assert describe_path(files, [tmp_path], src, True)["entries"] == []
    assert describe_path(files, [tmp_path], "unknown")["status"] == "missing"


def test_guard_alternating_actions_and_same_evidence(tmp_path):
    guard = InspectionGuard()
    a = dict(action="stat", path="a")
    b = dict(action="list_directory", path="b")
    assert guard.fresh([a, a, b], tmp_path) == [a, b]
    assert not guard.fresh([b, dict(a, path=str(tmp_path / "a"), line=15)], tmp_path)
    assert not guard.observe("[]")
    assert not guard.observe("other")
    assert guard.observe(" [] ")


def test_forced_reply_after_repeated_tool(tmp_path):
    files = FileOperations()
    files.set_working_root(tmp_path)
    calls = []

    class Client:
        def chat(self, *args, schema, **kwargs):
            calls.append(schema["properties"]["kind"]["enum"])
            return dict(kind="inspect", requests=[dict(action="stat", path="missing")],
                        changes=[], message="again")

    worker = ui.ProjectTaskWorker(Client(), files, "Inspect files", [], [], "test", 8192)
    errors = []
    worker.failed.connect(errors.append)
    worker.run()
    assert len(calls) == 3 and calls[-1] == ["reply"]
    assert errors and "Repeated" in errors[0]


@pytest.mark.parametrize("stderr", ["fatal: destination already exists", ""])
def test_false_success_and_duplicate_clone(tmp_path, monkeypatch, stderr):
    calls = []
    monkeypatch.setattr(gh.shutil, "which", lambda _: "git")

    class Fake:
        def __init__(self, command, **kwargs):
            calls.append(command)
            self.stdout = iter([stderr])
            meta = Path(command[-1]) / ".git"
            meta.mkdir(parents=True)
            (meta / "HEAD").write_text("ref: refs/heads/main")
            url = command[-2] if stderr else "https://github.com/other/repo"
            (meta / "config").write_text('[remote "origin"]\nurl = ' + url)

        def wait(self):
            return 0

    monkeypatch.setattr(gh.subprocess, "Popen", Fake)
    repo = gh.validate_github_url("https://github.com/example/repo")
    worker = gh.GitHubCloneWorker(tmp_path, [repo, repo])
    results = []
    worker.finished_cloning.connect(lambda good, bad: results.append((good, bad)))
    worker.run()
    assert len(calls) == 1 and not results[0][0] and len(results[0][1]) == 2
    assert not (tmp_path / "repo").exists()


def test_queue_isolated_import_and_cancel(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    store = Workspace(tmp_path / "LocalWorkspace")
    monkeypatch.setattr(ui, "Workspace", lambda: store)
    monkeypatch.setattr(ui.ChatWindow, "_check_status", lambda self: None)
    observed = []

    def chat(self, messages, *args, **kwargs):
        observed.append(messages)
        return dict(kind="reply", message="evidence " + str(len(observed)), changes=[])

    monkeypatch.setattr(ui.OllamaClient, "chat", chat)
    window = ui.ChatWindow()
    window._add_message("user", "private parent")
    window._remember("")
    parent = window.chat["id"]
    for prompt in ("first analysis", "second analysis", "cancel this"):
        window.composer.setPlainText(prompt)
        window._queue_analysis()
    ids = [c["id"] for c, _ in window.background.jobs]
    window.background.cancel(ids[2])
    deadline = time.monotonic() + 5
    while window.background.jobs and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(.005)
    assert len(observed) == 2 and "first analysis" not in str(observed[1])
    assert "private parent" not in str(observed)
    assert store.load_chat(ids[2])["job_status"] == "Cancelled"
    assert store.state["last_chat"] == parent
    window._import_result(ids[1])
    window._import_result(ids[1])
    assert len(window.conversation) == 2
    assert "evidence 2" in str(window._bounded_history())
    window.close()
    app.processEvents()


def test_repeated_read_can_finish_with_a_scoped_patch(tmp_path):
    files = FileOperations()
    files.set_working_root(tmp_path)
    target = tmp_path / "app.py"
    target.write_text("value = 1")
    calls = []

    class Client:
        def chat(self, *args, schema, **kwargs):
            calls.append(schema["properties"]["kind"]["enum"])
            if len(calls) < 3:
                return dict(kind="inspect", requests=[dict(action="read_section", path=str(target), line=1)],
                            changes=[], message="read")
            return dict(kind="proposal", message="edit", changes=[dict(operation="patch", path=str(target),
                        edits=[dict(old_text="value = 1", new_text="value = 2", expected_count=1)])])

    worker = ui.ProjectTaskWorker(Client(), files, "Modifica el valor del proyecto", [], [], "test", 8192)
    results, errors = [], []
    worker.completed.connect(results.append)
    worker.failed.connect(errors.append)
    worker.run()
    assert not errors and len(calls) == 3 and calls[-1] == ["reply", "proposal"]
    assert results[0]["_plan"].after[target] == b"value = 2"
    assert target.read_text() == "value = 1"


def test_edit_resumes_after_inspection_only_reply(tmp_path):
    files = FileOperations()
    files.set_working_root(tmp_path)
    target = tmp_path / "app.py"
    target.write_text("value = 1")
    calls = []

    class Client:
        def chat(self, messages, *args, **kwargs):
            calls.append(messages[-1]["content"])
            if len(calls) == 1:
                return dict(kind="inspect", message="", changes=[],
                            requests=[dict(action="stat", path=str(target))])
            if len(calls) == 2:
                return dict(kind="reply", message="Comprobé el archivo. No hice cambios.", changes=[])
            return dict(kind="proposal", message="Actualicé el valor",
                        changes=[dict(operation="patch", path=str(target),
                                      edits=[dict(old_text="value = 1", new_text="value = 2",
                                                  expected_count=1)])])

    worker = ui.ProjectTaskWorker(Client(), files, "Modifica el valor del proyecto", [], [], "local", 8192)
    results, errors = [], []
    worker.completed.connect(results.append)
    worker.failed.connect(errors.append)
    worker.run()
    assert not errors
    assert len(calls) == 3
    assert "requested file edits" in calls[-1]
    assert results[0]["_plan"].after[target] == b"value = 2"
    assert target.read_bytes() == b"value = 1"


def test_supervisor_does_not_require_writes_for_audit():
    from Harness import TaskSupervisor

    supervisor = TaskSupervisor()
    assert not supervisor.observe("old useful evidence")
    assert not supervisor.observe("new evidence")
    assert supervisor.observe("old useful evidence")
    assert supervisor.context(100).count("old useful evidence") == 1
    assert "new evidence" in supervisor.context(100)
    assert supervisor.missing_outcome(dict(kind="reply", changes=[], message="Found two links.")) is None
    assert supervisor.missing_outcome(dict(kind="reply", changes=[], message="  "))

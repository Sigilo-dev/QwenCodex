import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest
from PySide6.QtWidgets import QApplication

import ChatWindow as ui
import GitHubClone as git
from FileOperations import FileAccessError, FileOperations
from Workspace import Workspace


def checkout(path, url):
    meta = path / ".git"
    meta.mkdir(parents=True)
    (meta / "HEAD").write_text("ref: refs/heads/main")
    (meta / "config").write_text('[remote "origin"]\nurl = ' + url)


@pytest.mark.parametrize("url", ["git@github.com:Org/One.git", "ssh://git@github.com/org/one",
                                 "https://github.com/ORG/one.git"])
def test_existing_remotes_and_changed_origin(tmp_path, url):
    repo = git.validate_github_url("https://github.com/org/one")
    project = tmp_path / "one"
    checkout(project, url)
    plan = git.CheckoutPlan(tmp_path, [repo])
    assert plan.ready == [project] and not plan.pending
    (project / ".git" / "config").write_text('[remote "origin"]\nurl = https://github.com/other/one')
    plan.finish([])
    assert plan.blocked == [project] and not plan.ready


def test_creation_check_requires_matching_data(tmp_path):
    files = FileOperations()
    files.set_working_root(tmp_path)
    (tmp_path / "docs").mkdir()
    assert files.creation_verified(dict(operation="mkdir", path="docs"))
    (tmp_path / "a.md").write_bytes(b"changed")
    assert not files.creation_verified(dict(operation="create", path="a.md", new_text="original"))


@pytest.mark.parametrize("case", ["existing", "mixed", "partial", "conflict", "all_blocked", "cancel"])
def test_checkout_progress_and_verified_followups(case, tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    store = Workspace(tmp_path / "LocalWorkspace")
    monkeypatch.setattr(ui, "Workspace", lambda: store)
    monkeypatch.setattr(ui.ChatWindow, "_check_status", lambda self: None)
    monkeypatch.setattr(ui.CloneConfirmationDialog, "exec", lambda self: ui.QDialog.DialogCode.Accepted)
    monkeypatch.setattr(ui.QMessageBox, "question", lambda *a: pytest.fail("Unexpected approval for finished step"))
    root = tmp_path / "projects"
    a, b = root / "one", root / "two"
    first, second = "https://github.com/org/one", "https://github.com/org/two"
    checkout(a, first if case != "all_blocked" else "https://github.com/wrong/one")
    (a / "a.md").write_bytes(b"ready")
    if case in ("existing", "cancel"):
        checkout(b, second)
    if case in ("conflict", "all_blocked"):
        checkout(b, "https://github.com/other/two")
        (b / "keep.md").write_bytes(b"private")
    calls = []

    def run(worker):
        calls.append([r.name for r in worker.repositories])
        if case == "mixed":
            checkout(b, second)
            worker.finished_cloning.emit([str(b)], [])
        else:
            worker.finished_cloning.emit([], ["failed"])

    def chat(self, messages, *args, **kwargs):
        assert not window.files.is_authorized(b) if case in ("conflict", "partial") else True
        if case in ("conflict", "partial"):
            with pytest.raises(FileAccessError):
                window.files.require_authorized(b / "keep.md")
        prompt = messages[-1]["content"]
        name = "a.md" if prompt.startswith("Crea a.md") else "b.md"
        calls.append(name)
        return dict(kind="proposal", message="Create", changes=[
            dict(operation="create", path=str(a / name), new_text="ready")])

    monkeypatch.setattr(git.GitHubCloneWorker, "run", run)
    monkeypatch.setattr(ui.OllamaClient, "chat", chat)
    window = ui.ChatWindow()
    window._set_access_mode("ask")
    window.composer.setPlainText(f"1. Clona {first} y {second} en {root}\n2. Crea a.md\n3. Crea b.md")
    window.send_prompt()
    deadline = time.monotonic() + 7
    while window._busy() and time.monotonic() < deadline:
        app.processEvents()
        if window._pending_change:
            assert set(window._pending_change[0].after) == {a / "b.md"}
            window._resolve_change_preview(case != "cancel")
        time.sleep(.005)
    app.processEvents()
    assert not window._busy()
    assert (a / "a.md").read_bytes() == b"ready"
    if case == "all_blocked":
        assert not calls
    else:
        prefix = [["two"]] if case in ("partial", "mixed") else []
        assert calls == prefix + ["a.md", "b.md"]
        assert (a / "b.md").exists() == (case != "cancel")
        assert "✓" in window.conversation[1]["content"]
        if case != "cancel":
            assert "✓ Paso 2/2" in window.conversation[-1]["content"]
    if case in ("conflict", "all_blocked"):
        assert (b / "keep.md").read_bytes() == b"private"
        assert "⚠" in window.conversation[1]["content"]
    window.close()
    app.processEvents()

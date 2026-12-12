import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest
from PySide6.QtWidgets import QApplication

import ChatWindow as ui
import GitHubClone as git
from Workspace import Workspace


@pytest.mark.parametrize("template", [
    "Clona en {p} y cambia README.md",
    'Clona en "{p}" y cambia README.md',
    "Clona en «{p}» y cambia README.md",
    "Clona en {p}. Cambia README.md",
    "Clona en {p}: cambia README.md",
    "Clona en {p} -> cambia README.md",
    "Clona en {p} cambia README.md",
    "Clona en {p}\\{{nombre del repositorio}}\ncambia README.md",
    "Clona en {p}\nLuego cambia README.md",
])
def test_path_and_instruction(template, tmp_path):
    path = tmp_path / "Mis proyectos"
    prompt = template.format(p=path)
    assert git.extract_destination_folder(prompt) == path
    assert "cambia readme.md" in git.clone_followup(prompt).lower()


def test_clone_alone_does_not_prompt_for_edits(tmp_path):
    assert not git.clone_followup(f'Clona https://github.com/example/create en "{tmp_path}/Edit"')
    assert "sin borrar" in git.clone_followup(f"Clona en {tmp_path} y sin borrar nada, cambia README.md")


@pytest.mark.parametrize("case", ["new", "reuse", "cancel", "failed", "unrequested_delete"])
def test_approval_and_continuation(case, tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    store = Workspace(tmp_path / "LocalWorkspace")
    monkeypatch.setattr(ui, "Workspace", lambda: store)
    monkeypatch.setattr(ui.ChatWindow, "_check_status", lambda self: None)
    monkeypatch.setattr(ui.CloneConfirmationDialog, "exec", lambda self:
                        ui.QDialog.DialogCode.Rejected if case == "cancel" else ui.QDialog.DialogCode.Accepted)
    monkeypatch.setattr(ui.QMessageBox, "question", lambda *a: ui.QMessageBox.StandardButton.Yes)
    root = tmp_path / "Mis proyectos"
    project = root / "repo"
    file = project / "README.md"
    calls = []

    def prepare():
        (project / ".git").mkdir(parents=True)
        (project / ".git" / "HEAD").write_text("ref: refs/heads/main")
        (project / ".git" / "config").write_text('[remote "origin"]\nurl = https://github.com/org/repo.git')
        file.write_text("Old")

    if case == "reuse":
        prepare()

    def run(worker):
        calls.append("clone")
        if case == "failed":
            worker.finished_cloning.emit([], ["failed"])
        else:
            prepare()
            worker.finished_cloning.emit([str(project)], [])

    def chat(self, messages, *args, **kwargs):
        calls.append("edit")
        assert "cambia README.md" in messages[-1]["content"]
        assert "Clona https" not in messages[-1]["content"]
        change = dict(operation="replace", path=str(file), old_text="Old", new_text="New")
        if case == "unrequested_delete":
            change = dict(operation="delete", path=str(file))
        return dict(kind="proposal", message="Update", changes=[change])

    monkeypatch.setattr(git.GitHubCloneWorker, "run", run)
    monkeypatch.setattr(ui.OllamaClient, "chat", chat)
    window = ui.ChatWindow()
    window._set_access_mode("ask")
    window.composer.setPlainText(f"Clona https://github.com/org/repo en {root} y cambia README.md de Old a New")
    window.send_prompt()
    deadline = time.monotonic() + 8
    while window._busy() and time.monotonic() < deadline:
        app.processEvents()
        if window._pending_change:
            assert file.read_text() == "Old"
            assert window._pending_change[0].task_scopes == (project,)
            window._resolve_change_preview(True)
        time.sleep(.005)
    app.processEvents()
    assert not window._busy()
    if case in ("cancel", "failed"):
        assert calls == ([] if case == "cancel" else ["clone"])
        assert not file.exists()
    else:
        assert calls == (["edit"] if case == "reuse" else ["clone", "edit"])
        assert file.read_text() == ("Old" if case == "unrequested_delete" else "New")
        assert len([m for m in window.conversation if m["role"] == "user"]) == 1
    window.close()
    app.processEvents()

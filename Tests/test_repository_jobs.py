import os
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from ChangeHistory import ChangeHistory
from FileOperations import FileAccessError, FileOperations
from GitHubClone import CheckoutPlan
from RepositoryJobs import Fork, primary_repositories, split_checkouts, fork_spec, original_folder


def assignment(root):
    return f"""Clonación: Clona el repositorio original en la carpeta {root}. Guarda el repositorio modificado en la carpeta {root.parent}.
Cambia los nombres de todas las funciones, rutas y documentación.
### Repositorio Original
- **GitHub Link**: https://github.com/example/alpha
- **Auxiliares/Referencias**:
  - https://github.com/example/beta
- **Nombre Nuevo**: {chr(96)}new-lib{chr(96)}"""


def test_planner_treats_reference_as_data(tmp_path):
    prompt = assignment(tmp_path)
    assert [repo.name for repo in primary_repositories(prompt)] == ["alpha"]
    if os.name == "nt":
        assert fork_spec(prompt) == ("new-lib", tmp_path.parent / "new-lib")
        assert original_folder(prompt) == tmp_path
    assert not fork_spec("No renombres todas las funciones\nNombre nuevo: bad")
    assert len(primary_repositories(prompt.replace("Clona el", "Clona ambos, el"))) == 2


def test_independent_units_never_redirect_blocked_targets(tmp_path):
    repos = primary_repositories("Clona https://github.com/org/a1 y https://github.com/org/b2")
    plan = CheckoutPlan(tmp_path, repos)
    assert list(split_checkouts(["Actualiza ambos", "Revisa b2"], plan)) == [
        ("Actualiza ambos", tmp_path / "a1"), ("Actualiza ambos", tmp_path / "b2"),
        ("Revisa b2", tmp_path / "b2")]


@pytest.fixture
def context(tmp_path):
    source = tmp_path / "alpha"
    (source / ".git").mkdir(parents=True)
    (source / ".git" / "config").write_text("unrelated")
    (source / "node_modules").mkdir()
    (source / "LICENSE").write_text("Copyright alpha")
    (source / "package.json").write_text('{"name":"alpha"}')
    (source / "index.ts").write_text("export function Hello(){return 123}")
    for i in range(23):
        (source / f"doc{i}.md").write_text("# alpha\nCopyright alpha\n")
    job = Fork(source, tmp_path / "new-lib", "new-lib", assignment(tmp_path), "demo")
    files = FileOperations()
    files.set_working_root(source)
    files.authorize_root(tmp_path)
    files.task_scopes = (source, job.target)
    worker = SimpleNamespace(files=files, isInterruptionRequested=lambda: False,
                             progress=SimpleNamespace(emit=lambda _: None))
    return job, worker, ChangeHistory(tmp_path / "versions")


def test_verified_units_resume_batch_and_undo(context):
    job, worker, history = context
    for phase in job.phases():
        for _ in range(4):
            result = job.run(worker, phase, history.entries)
            if result["kind"] == "reply":
                break
            plan = result["_plan"]
            worker.files.apply_changes(plan, history)
    assert "Copia verificada" in result["message"]
    assert not (job.target / ".git").exists() and not (job.target / "node_modules").exists()
    assert (job.source / "doc1.md").read_text().startswith("# alpha")
    assert (job.target / "doc1.md").read_text() == "# new-lib\nCopyright alpha\n"
    assert "NewLibHello" in (job.target / "index.ts").read_text()
    assert [len(e["after"]) for e in history.entries[:2]] == [3, 20]
    for phase in job.phases():
        assert job.run(worker, phase, history.entries)["kind"] == "reply"
    for _ in range(4):
        worker.files.undo(history)
    assert not job.target.exists() and (job.source / "index.ts").exists()


def test_existing_destination_and_external_edits_are_preserved(context):
    job, worker, history = context
    phase = next(job.phases())
    job.target.mkdir()
    with pytest.raises(FileAccessError, match="sobrescribir"):
        job.run(worker, phase, [])
    job.target.rmdir()
    worker.files.apply_changes(job.run(worker, phase, [])["_plan"], history)
    path = job.target / "index.ts"
    path.write_text("user changes")
    with pytest.raises(FileAccessError, match="difiere"):
        job.run(worker, phase, history.entries)
    assert path.read_text() == "user changes"


def test_stop_before_copy(context):
    job, worker, _ = context
    worker.isInterruptionRequested = lambda: True
    with pytest.raises(FileAccessError, match="Cancelado"):
        job.run(worker, next(job.phases()), [])
    assert not job.target.exists()


def test_two_repos_retry_inspection_once_then_advance(tmp_path, monkeypatch):
    import time
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication
    import ChatWindow as ui
    from Workspace import Workspace

    app = QApplication.instance() or QApplication([])
    store = Workspace(tmp_path / "LocalWorkspace")
    monkeypatch.setattr(ui, "Workspace", lambda: store)
    monkeypatch.setattr(ui.ChatWindow, "_check_status", lambda self: None)
    w = ui.ChatWindow()
    w._set_access_mode("full")
    root = store.projects_dir
    calls = []
    for name in ("first", "second"):
        project = root / name
        (project / ".git").mkdir(parents=True)
        (project / ".git/HEAD").write_text("ref: refs/heads/main")
        (project / ".git/config").write_text(f'[remote "origin"]\nurl = https://github.com/org/{name}.git')
        (project / "README.md").write_text("Old")

    def chat(messages, *args, **kwargs):
        path = w.files.working_root
        calls.append(path.name)
        assert w.files.task_scopes == (path,)
        if len(calls) == 1:
            return dict(kind="reply", message="Inspeccionando...", changes=[])
        return dict(kind="proposal", message="Edit", changes=[
            dict(operation="replace", path=str(path / "README.md"), old_text="Old", new_text="New")])

    monkeypatch.setattr(w.client, "chat", chat)
    w.composer.setPlainText(f'Clona https://github.com/org/first y https://github.com/org/second en "{root}" y cambia README.md de Old a New')
    w.send_prompt()
    until = time.monotonic() + 15
    while time.monotonic() < until:
        app.processEvents()
        if not w._busy() and not w._checkout_run:
            break
        time.sleep(.01)
    assert calls == ["first", "first", "second"]
    assert all((root / n / "README.md").read_text() == "New" for n in ("first", "second"))
    assert "Paso 2/2 verificado" in w.conversation[-1]["content"]
    w.close()
    w.deleteLater()
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()

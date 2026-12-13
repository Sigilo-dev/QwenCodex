import time
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

import ChatWindow as ui
import Documents
from ChangeHistory import ChangeHistory
from FileOperations import FileAccessError, FileOperations
from GitHubClone import checkout_steps
from ProjectRename import prepare_rename, requested_brand
from Workspace import Workspace


def test_compiler_rename(tmp_path):
    root = tmp_path / "alpha"
    root.mkdir()
    files = FileOperations()
    files.set_working_root(root)
    history = ChangeHistory(tmp_path / "versions")
    (root / "package.json").write_text('{"name":"alpha"}')
    component = root / "button.tsx"
    component.write_text('export function Button(){return <button/>}\n'
                         'const useResult = () => Button();\nconst props = {useResult};\n')
    main = root / "main.ts"
    main.write_text('import { Button } from "alpha"; const label = "Button"; Button()')
    plan = prepare_rename(files, root, "blue-fox", lambda _: None, lambda: False)
    assert plan.validation["renamed"] == 2
    files.apply_changes(plan, history)
    assert "BlueFoxButton as Button" in component.read_text()
    assert "useResult: useBlueFoxResult" in component.read_text()
    assert 'from "blue-fox"' in main.read_text() and 'label = "Button"' in main.read_text()
    assert isinstance(prepare_rename(files, root, "blue-fox", lambda _: None, lambda: False), str)
    files.undo(history)
    assert "BlueFox" not in component.read_text()


def test_brand_after_clone():
    task, = checkout_steps('Clona https://github.com/org/repo y modifica todas las funciones '
                           'para cambiarles el nombre y pon "Blue-fox " como nombre de la fork')
    assert requested_brand(task) == 'blue-fox'
    assert requested_brand("No renombres todas las funciones con prefijo blue-fox") is None


def test_page_constraints():
    with pytest.raises(FileAccessError):
        Documents.validate_page("<html><body>incomplete", "")
    with pytest.raises(FileAccessError):
        Documents.validate_page("<html><style>p{}</style><body><script>let = ;</script></body></html>", "js")
    with pytest.raises(FileAccessError, match="anchor"):
        Documents.validate_page('<html><style>p{}</style><body><a href="#missing">x</a></body></html>', "")
    assert Documents.page_target("Modifica index.html", Path("."), []) is None


@pytest.fixture
def window(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    store = Workspace(tmp_path / "LocalWorkspace")
    monkeypatch.setattr(ui, "Workspace", lambda: store)
    monkeypatch.setattr(ui.ChatWindow, "_check_status", lambda self: None)
    w = ui.ChatWindow()
    w._set_access_mode("full")
    yield app, w
    w.close()


def run_prompt(window, prompt):
    app, w = window
    w.composer.setPlainText(prompt)
    w.send_prompt()
    until = time.monotonic() + 10
    while w._busy() and time.monotonic() < until:
        app.processEvents()
        time.sleep(.01)
    app.processEvents()
    assert not w._busy()


def test_real_desktop_resolution_and_retry(window, monkeypatch, tmp_path):
    _, w = window
    desktop = tmp_path / "redirected desktop"
    desktop.mkdir()
    (desktop / "gush.html").write_text("keep")
    monkeypatch.setattr(Documents.QStandardPaths, "writableLocation", lambda _: str(desktop))
    html = "<html><head><style>p{color:red}</style></head><body><p>Gush</p></body></html>"
    responses = iter(["<html>", html])
    def chat(*args, document, **kwargs):
        assert document
        return dict(content=next(responses), _ollama={})
    monkeypatch.setattr(w.client, "chat", chat)
    run_prompt(window, 'Deja en mi desktop una web para "Gush" en un solo archivo .html')
    assert (desktop / "gush.html").read_text() == "keep"
    assert (desktop / "gush-2.html").read_text() == html


def test_numbered_plan_validates_before_next_step(window, monkeypatch):
    _, w = window
    root = w.workspace.projects_dir
    calls = []
    def chat(messages, *args, **kwargs):
        calls.append(messages[-1]["content"])
        name = "a.txt" if len(calls) == 1 else "b.txt"
        if len(calls) == 2:
            assert (root / "a.txt").read_text() == "ok"
        return dict(kind="proposal", message="ok", changes=[
            dict(operation="create", path=str(root / name), new_text="ok")])
    monkeypatch.setattr(w.client, "chat", chat)
    run_prompt(window, "1. Crea a.txt\n2. Crea b.txt")
    assert len(calls) == 2 and (root / "b.txt").exists()
    assert w._checkout_run is None

def test_invalid_patch_is_repaired_once(window, monkeypatch):
    _, w = window
    target = w.workspace.projects_dir / "demo.txt"
    target.write_text("original")
    candidates = iter(["typo", "original"])
    def chat(*a, **kw):
        return dict(kind="proposal", message="edit", changes=[
            dict(operation="replace", path=str(target), old_text=next(candidates), new_text="updated")])
    monkeypatch.setattr(w.client, "chat", chat)
    run_prompt(window, "Edit demo.txt")
    assert target.read_text() == "updated"
    assert len(w.history.entries) == 1

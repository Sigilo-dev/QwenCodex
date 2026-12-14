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


def test_workspace_rename_keeps_framework_exports_and_package_references(tmp_path):
    import json

    root = tmp_path / "alpha"
    library = root / "packages" / "alpha"
    app = root / "apps" / "www"
    page = app / "app" / "page.tsx"
    page.parent.mkdir(parents=True)
    library.mkdir(parents=True)
    (root / "package.json").write_text('{"name":"alpha-monorepo","scripts":{"build":"pnpm --filter alpha build"}}')
    (library / "package.json").write_text('{"name":"alpha"}')
    (app / "package.json").write_text('{"name":"www","dependencies":{"alpha":"workspace:*"}}')
    (root / "pnpm-lock.yaml").write_text("importers:\n  apps/www:\n    dependencies:\n      alpha:\n        specifier: workspace:*\n")
    (library / "index.ts").write_text("export function render(){return 'content'}")
    page.write_text('import {render} from "alpha"; export function generateMetadata(){return {title: render()}}')
    worker = app / "worker.ts"
    worker.write_text('export async function loadWorker(){return import("alpha/worker")}')
    registry = app / "registry.mjs"
    registry.write_text('const spec = "original"; const dependencies = new Set();\n'
                        'if (spec.startsWith("alpha")) dependencies.add(' + chr(96)
                        + 'alpha@^' + chr(36) + '{version}' + chr(96) + ');\n'
                        '// import("alpha")\nconst brandLabel = "alpha";')
    files = FileOperations()
    files.set_working_root(root)
    history = ChangeHistory(tmp_path / "versions")
    plan = prepare_rename(files, root, "bend-photo", lambda _: None, lambda: False)
    files.apply_changes(plan, history)

    assert json.loads((library / "package.json").read_text())["name"] == "bend-photo"
    assert json.loads((root / "package.json").read_text())["scripts"]["build"] == "pnpm --filter bend-photo build"
    assert '"bend-photo":"workspace:*"' in (app / "package.json").read_text()
    assert "\n      bend-photo:\n" in (root / "pnpm-lock.yaml").read_text()
    assert "bendPhotoRender as render" in (library / "index.ts").read_text()
    assert 'import {render} from "bend-photo"' in page.read_text()
    assert "bendPhotoGenerateMetadata as generateMetadata" in page.read_text()
    assert "export function bendPhotoGenerateMetadata" not in page.read_text()
    assert 'import("bend-photo/worker")' in worker.read_text()
    assert 'spec.startsWith("bend-photo")' in registry.read_text()
    assert 'bend-photo@^' in registry.read_text()
    assert '// import("alpha")' in registry.read_text() and 'brandLabel = "alpha"' in registry.read_text()
    assert requested_brand("Renombra todas las funciones con prefijo bend-photo sin romper referencias.") == "bend-photo"


def test_calendar_followup(window, monkeypatch, tmp_path):
    _, w = window
    desktop = tmp_path / "desktop"
    desktop.mkdir()
    monkeypatch.setattr(Documents.QStandardPaths, "writableLocation", lambda _: str(desktop))
    calls, opened = [], []
    html = "<html><head><style>p{color:red}</style></head><body><p>Calendario</p></body></html>"
    def chat(messages, *args, document, **kwargs):
        assert document and "calendario" in messages[-1]["content"]
        calls.append(1)
        return dict(content=html, _ollama={})
    monkeypatch.setattr(w.client, "chat", chat)
    monkeypatch.setattr(ui.QDesktopServices, "openUrl", lambda url: opened.append(Path(url.toLocalFile())) or True)
    target = desktop / "calendario.html"
    target.write_text("keep")
    run_prompt(window, "Crea enmi escritorio una web que sea un calendario")
    assert target.read_text() == "keep"
    actual = desktop / "calendario-2.html"
    assert actual.read_text() == html
    run_prompt(window, "NO VEO EL .HTML EN MI ESCRITORIO")
    assert str(actual) in w.conversation[-1]["content"]
    run_prompt(window, "Donde esta el arcihivo html abrelo para verlo")
    assert opened == [actual]
    actual.unlink()
    run_prompt(window, "Ábrelo")
    assert "no existe" in w.conversation[-1]["content"] and opened == [actual]
    run_prompt(window, "No exisste ya lo comprobe hazlo")
    assert actual.read_text() == html and len(calls) == 2


def test_naming_no_repository(window, monkeypatch):
    _, w = window
    monkeypatch.setattr(w.files, "build_context", lambda *a: pytest.fail("unexpected retrieval"))
    def chat(messages, *args, direct, **kw):
        assert direct
        return dict(message="Nombre " * 100 + "Final")
    monkeypatch.setattr(w.client, "chat", chat)
    for prompt in ["Dame nombres cortos", "Dame 20 en orden", "prueba con nombres de artistas"]:
        run_prompt(window, prompt)
        assert w.conversation[-1]["content"].endswith("Final")


def test_folder_is_not_file(tmp_path):
    folder = tmp_path / "page.html"
    folder.mkdir()
    assert "carpeta" in ui.describe_file(folder)
    assert "no existe" in ui.describe_file(tmp_path / "missing.html")


def test_edit_last_page_from_unrelated_project(window, monkeypatch, tmp_path):
    _, w = window
    desktop = tmp_path / "external"
    desktop.mkdir()
    monkeypatch.setattr(Documents.QStandardPaths, "writableLocation", lambda _: str(desktop))
    html = "<html><head><style>p{color:red}</style></head><body><p>Calendario</p></body></html>"
    attempts = []
    def chat(messages, *args, **kw):
        if kw.get("document"):
            return dict(content=html, _ollama={})
        assert kw["schema"] == Documents.EDIT_SCHEMA
        assert html in messages[1]["content"]
        attempts.append(1)
        if len(attempts) == 1:
            return dict(edits=[dict(old_text="missing", new_text="x")])
        return dict(summary="Añadí eventos", edits=[dict(old_text="Calendario", new_text="Calendario de eventos")])
    monkeypatch.setattr(w.client, "chat", chat)
    run_prompt(window, "Deja en mi escritorio un archivo .html con un calendario")
    target = desktop / "calendario.html"
    assert target.read_text() == html
    run_prompt(window, "Ahora puedes hacer que aparezcan los eventos en el")
    assert target.read_text() == html.replace("Calendario", "Calendario de eventos")
    assert str(target) in w.conversation[-1]["content"] and len(attempts) == 2
    w.files.undo(w.history)
    assert target.read_text() == html


def test_edit_file_existing_text_and_concurrent_change(window, monkeypatch):
    _, w = window
    target = w.files.working_root / "notes.txt"
    target.write_text("Old")
    def chat(*args, **kw):
        target.write_text("External")
        return dict(summary="Edit", edits=[dict(old_text="Old", new_text="New")])
    monkeypatch.setattr(w.client, "chat", chat)
    run_prompt(window, "Modifica notes.txt para que diga New")
    assert target.read_text() == "External"
    assert "cambió" in w.conversation[-1]["content"]


def test_edit_intent_is_not_a_check(tmp_path):
    target = tmp_path / "calendario.html"
    for request in ("Ahora puedes hacer que aparezcan los feriados de peru en el", "Mejora la web", "Cambia el fondo"):
        assert Documents.edit_target(request, [], {1: str(target)}, tmp_path) == target
    for request in ("¿Existe el calendario?", "Ábrelo", "No lo modifiques", "Crea otro archivo"):
        assert Documents.edit_target(request, [], {1: str(target)}, tmp_path) is None


def test_snapshot_edits_preserve_original_offsets_and_blank_line_spaces():
    source = "alpha\n    \nbeta\ngamma\n"
    edits = [{"old_text": "alpha\n\nbeta", "new_text": "alpha\n\nbeta\ngamma"},
             {"old_text": "gamma", "new_text": "changed"}]
    assert Documents.resolve_edits(source, edits) == ("alpha\n    \nbeta\ngamma\nchanged\n", 2)


def test_edit_conflict_hints_never_apply_approximate_matches():
    source = "header\nconst month = 2;\nfooter"
    with pytest.raises(Documents.PatchConflict) as caught:
        Documents.resolve_edits(source, [{"old_text": "const month = 1;", "new_text": "incorrect"}])
    assert "const month = 2;" in caught.value.hint
    with pytest.raises(Documents.PatchConflict):
        Documents.resolve_edits("aa aa", [{"old_text": "aa", "new_text": "b"}])
    with pytest.raises(Documents.PatchConflict):
        Documents.resolve_edits("abcdef", [{"old_text": "abc", "new_text": "1"},
                                            {"old_text": "cde", "new_text": "2"}])


def test_same_insertion_inside_two_contexts_is_applied_once():
    source = "top\nleft\nright\nbottom"
    edits = [dict(old_text="left\nright", new_text="left\ninserted\nright"),
             dict(old_text=source, new_text="top\nleft\ninserted\nright\nbottom")]
    assert Documents.resolve_edits(source, edits) == ("top\nleft\ninserted\nright\nbottom", 1)
    edits[1]["new_text"] = "top\nleft\nother\nright\nbottom"
    with pytest.raises(Documents.PatchConflict):
        Documents.resolve_edits(source, edits)


def test_validate_after_folder_and_noop(window, monkeypatch, tmp_path):
    _, w = window
    desktop = tmp_path / "Desktop"
    desktop.mkdir()
    monkeypatch.setattr(Documents.QStandardPaths, "writableLocation", lambda _: str(desktop))
    html = "<html><style>p{color:red}</style><body>Calendario<script>let phase=1;</script></body></html>"
    def chat(messages, *args, **kwargs):
        if kwargs.get("document"):
            return dict(content=html, _ollama={})
        if kwargs.get("schema") == Documents.EDIT_SCHEMA:
            return dict(edits=[dict(old_text="Calendario", new_text="Calendario")])
        return dict(kind="proposal", message="mkdir", changes=[
            dict(operation="mkdir", path=str(w.files.working_root / "backup"))])
    monkeypatch.setattr(w.client, "chat", chat)
    run_prompt(window, "Crea en mi escritorio una web con un calendario")
    path = desktop / "calendario.html"
    before = path.stat().st_mtime_ns
    run_prompt(window, "Ahora cambia el fondo del calendario")
    message = w.conversation[-1]["content"]
    assert "coincide" in message and "JavaScript" in message and "CSS" in message
    assert path.stat().st_mtime_ns == before and len(w.history.entries) == 1
    run_prompt(window, "Crea una carpeta backup")
    assert len(w.history.entries) == 2
    monkeypatch.setattr(w.client, "chat", lambda *a, **k: pytest.fail("unexpected model call"))
    run_prompt(window, "VALIDALOS AHORA")
    assert str(path) in w.conversation[-1]["content"] and "JavaScript" in w.conversation[-1]["content"]
    path.write_text(html.replace("phase=1", "phase="))
    run_prompt(window, "Valídalos ahora")
    assert "Detecté errores de sintaxis en JavaScript" in w.conversation[-1]["content"]
    assert len(w.history.entries) == 2


def test_validation_without_target_never_creates_anything(window, monkeypatch):
    _, w = window
    monkeypatch.setattr(w.client, "chat", lambda *a, **k: pytest.fail("unexpected model call"))
    run_prompt(window, "Valida los cambios")
    assert "Indica la ruta" in w.conversation[-1]["content"]
    run_prompt(window, "Valida missing.html")
    assert "no existe" in w.conversation[-1]["content"]
    assert not w.history.entries


@pytest.mark.parametrize("prompt", [
    "Hcisite los cambios entonces?", "¿Hiciste los cambios?", "Ya lo hiciste?",
    "¿Se aplicaron los cambios?", "Guardaste el archivo?", "Did you make the changes?",
    "¿Qué cambió?", "Ya quedó?", "¿Está listo?",
])
def test_retrospective_question_does_not_allow_changes(prompt):
    assert Documents.status_question(prompt)
    assert Documents.information_only(prompt)


def test_status_after_backup_never_invents_new_directory(window, monkeypatch):
    _, w = window
    root = w.files.working_root
    target = root / "calendar.txt"
    target.write_text("old")
    backup = root / "v4"
    def chat(*args, **kwargs):
        if kwargs.get("schema") == Documents.EDIT_SCHEMA:
            return dict(summary="Cambié el texto.", edits=[dict(old_text="old", new_text="new")])
        return dict(kind="proposal", message="mkdir", changes=[dict(operation="mkdir", path=str(backup))])
    monkeypatch.setattr(w.client, "chat", chat)
    run_prompt(window, "Modifica calendar.txt")
    assert target.read_text() == "new"
    run_prompt(window, "Crea una carpeta v4")
    assert backup.is_dir()
    monkeypatch.setattr(w.client, "chat", lambda *a, **kw: pytest.fail("status must not call model"))
    run_prompt(window, "Hcisite los cambios entonces?")
    reply = w.conversation[-1]["content"]
    assert "v4" in reply and "sigue en el archivo" in reply
    target.write_text("external")
    run_prompt(window, "¿Hiciste los cambios?")
    assert "cambió desde" in w.conversation[-1]["content"]
    assert target.read_text() == "external" and len(w.history.entries) == 2


def test_informational_query_rejects_model_writes_in_full_access(window, monkeypatch):
    _, w = window
    path = w.files.working_root / "v5"
    def chat(*args, **kwargs):
        assert kwargs["schema"]["properties"]["changes"]["maxItems"] == 0
        return dict(kind="proposal", message="mkdir", changes=[dict(operation="mkdir", path=str(path))])
    monkeypatch.setattr(w.client, "chat", chat)
    run_prompt(window, "¿Cómo funciona este calendario?")
    assert not path.exists() and not w.history.entries
    assert "No modifiqué" in w.conversation[-1]["content"]


@pytest.mark.parametrize("prompt", [
    "tienes que cambiar gpt 6.2 Astra por gpt 6.3 Astra En toda la skill no solo ese documento",
    "Reemplaza todo lo que es astra 6.2 por astra 6.3 y luego dime los archivos",
    "en este repositorio existen documentos donde se menciona a GPT 6.2 astra, y en este caso "
    "estaremos reemplazándolo por GPT 6.3 astra en todos los documentos",
])
def test_project_version_change_across_hidden_directories(window, monkeypatch, prompt):
    _, w = window
    root = w.workspace.projects_dir / "sample"
    skill = root / ".agents" / "skills" / "demo" / "SKILL.md"
    config = root / ".codex" / "role.toml"
    for path in (skill, config):
        path.parent.mkdir(parents=True)
    skill.write_bytes(b"GPT-6.2 Astra, Astra 6.2\r\nGPT-6.2 Sol; Astra 6.20; Astra 6.2.1\r\n")
    config.write_bytes(b'model = "gpt-6.2-astra"\r\n')
    w.files.set_working_root(root)
    monkeypatch.setattr(w.client, "chat", lambda *a, **kw: pytest.fail("Unnecessary inference"))
    run_prompt(window, prompt)
    assert "3 reemplazos" in w.current_message.text
    assert str(config) not in w.current_message.text
    assert {row.path for row in w.current_message.preview.rows} == {config, skill}
    assert skill.read_bytes() == b"GPT-6.3 Astra, Astra 6.3\r\nGPT-6.2 Sol; Astra 6.20; Astra 6.2.1\r\n"
    assert config.read_bytes() == b'model = "gpt-6.3-astra"\r\n'
    run_prompt(window, prompt)
    assert "No hice cambios" in w.current_message.text
    assert len(w.history.entries) == 1


def test_clone_typo_keeps_replacement_and_constraints():
    from GitHubClone import checkout_steps
    from ProjectReplacement import parse_request
    prompt = ("Clona este modelo remplza todo lo que es astra 6.2 por astra 6.3 y luego dime los archivos donde los remplazaste.\n"
              "https://github.com/example/project\nAun no hagas un commit, ni push , solo dime para yo revisarlo manualmente")
    step, = checkout_steps(prompt)
    assert step.startswith("reemplaza") and "ni push" in step
    assert parse_request(step)[-2:] == ("astra 6.2", "astra 6.3")


def test_folder_proposal_does_not_complete_edit(window, monkeypatch):
    _, w = window
    root = w.files.working_root
    target = root / "app.py"
    target.write_text("x = 1")
    calls = []
    def chat(*args, **kwargs):
        calls.append(1)
        item = (dict(operation="mkdir", path=str(root)) if len(calls) == 1 else
                dict(operation="replace", path=str(target), old_text="x = 1", new_text="x = 2"))
        return dict(kind="proposal", message="edit", changes=[item])
    monkeypatch.setattr(w.client, "chat", chat)
    run_prompt(window, "Modifica el valor de x del proyecto a 2")
    assert target.read_text() == "x = 2" and len(calls) == 2


def test_literal_replacement_and_scope_limits():
    from ProjectReplacement import parse_request
    for prompt in ("no cambies Astra 6.2 por Astra 6.3 en todo el proyecto",
                   "cambia Astra 6.2 por Astra 6.3 en todo excepto tests",
                   "cambia Astra 6.2 por Astra 6.3 solo en README.md",
                   "explica cómo cambiar todo Astra 6.2 por Astra 6.3"):
        assert parse_request(prompt) is None
    assert parse_request('Cambia "Blue Fox" por "Red Fox" en todo el proyecto')[-2:] == ("Blue Fox", "Red Fox")


def test_input_transform_protects_user_data_and_negations():
    from PromptInput import process_input
    data = ('"remplza" por "cambai" en todo el proyecto. No hagas commit ni push. '
            'Dime los archivos. https://github.com/me/remplza\n'
            'E:\\demo\\remplza.py\n\x60\x60\x60\nremplza\n\x60\x60\x60')
    task = process_input("remplza " + data)
    assert task.text == "reemplaza " + data
    assert task.editing and task.local_only and task.list_files
    assert process_input(task.text) == task
    literal = "Crea un archivo con el texto: remplza todo"
    assert process_input(literal).text == literal
    assert process_input("no cambai eso").text == "no cambai eso"


def test_model_gets_normalized_request_but_chat_keeps_original(window, monkeypatch):
    _, w = window
    prompt = "Por favor modifca el valor principal y dime los archivos. Sin commit ni push."
    seen = []
    def chat(messages, *args, **kwargs):
        seen.extend(messages)
        return dict(kind="reply", changes=[], message="Indica el archivo")
    monkeypatch.setattr(w.client, "chat", chat)
    run_prompt(window, prompt)
    assert prompt in [message["content"] for message in w.conversation]
    assert "modifica el valor" in seen[-1]["content"]
    assert "Do not commit or push" in seen[0]["content"]


def test_explicit_web_command_bypasses_project_tools(window, monkeypatch):
    import WebResearch

    def research(worker, request):
        assert request.text == "documentación de Python"
        assert worker.files is None and worker.previous == []
        return {"kind": "reply", "message": "Encontré la fuente pública.", "changes": []}

    monkeypatch.setattr(WebResearch, "research", research)
    run_prompt(window, "/web documentación de Python")
    assert window[1].conversation[-1]["content"] == "Encontré la fuente pública."

def wait_queue(app, condition, timeout=10):
    deadline = time.monotonic() + timeout
    while not condition() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(.01)
    assert condition()


def test_same_chat_queue_waits_and_keeps_history_and_draft(window, monkeypatch):
    from threading import Event

    app, w = window
    calls = []
    released = Event()
    chat_id = w.chat["id"]

    def chat(self, messages, *args, **kwargs):
        calls.append([item["content"] for item in messages if item["role"] != "system"])
        if len(calls) == 1:
            assert released.wait(5)
            return {"kind": "reply", "message": "Respuesta inicial", "changes": []}
        return {"kind": "reply", "message": "Otra respuesta", "changes": []}

    monkeypatch.setattr(ui.OllamaClient, "chat", chat)
    try:
        for prompt in ("Hola inicial", "Hola siguiente", "Hola tercero"):
            w.composer.setPlainText(prompt)
            w.send_prompt()
        assert [item["prompt"] for item in w.prompt_queue.waiting()] == ["Hola siguiente", "Hola tercero"]
        assert w.composer.isEnabled()
        w.composer.setPlainText("Borrador sin enviar")
    finally:
        released.set()
    wait_queue(app, lambda: all(item["state"] == "done" for item in w.prompt_queue.items))
    assert len(calls) == 3 and "Respuesta inicial" in calls[1]
    assert w.chat["id"] == chat_id
    assert [item["content"] for item in w.conversation if item["role"] == "user"] == [
        "Hola inicial", "Hola siguiente", "Hola tercero"]
    assert w.composer.toPlainText() == "Borrador sin enviar"


def test_independent_queue_creates_separate_chats_in_order(window, monkeypatch):
    app, w = window
    initial_chat = w.chat["id"]
    calls = []

    def chat(self, messages, *args, **kwargs):
        calls.append((w.chat["id"], [item["content"] for item in messages if item["role"] == "user"]))
        return {"message": "Resultado independiente"}

    monkeypatch.setattr(ui.OllamaClient, "chat", chat)
    w.composer.setPlainText("Borrador original")
    w.show_prompt_queue()
    page = w.prompt_queue_page
    page.editor.setPlainText("Redacta un prompt para un jardín\n===\nRedacta un prompt para una cocina")
    page.add.click()
    assert len(w.prompt_queue.waiting()) == 2
    wait_queue(app, lambda: all(item["state"] == "done" for item in w.prompt_queue.items))
    first, second = calls
    assert first[0] != second[0] and initial_chat not in {first[0], second[0]}
    assert first[1] == ["Redacta un prompt para un jardín"]
    assert second[1] == ["Redacta un prompt para una cocina"]
    assert w.workspace.load_chat(initial_chat)["draft"] == "Borrador original"
    assert w.workspace.load_chat(first[0])["messages"][-1]["content"] == "Resultado independiente"


def test_prompt_queue_waits_for_approval_and_file_write(window, monkeypatch):
    app, w = window
    w._set_access_mode("ask")
    target = w.files.working_root / "queued.txt"
    verified = []

    def chat(self, messages, *args, **kwargs):
        verified.append(target.read_text(encoding="utf-8"))
        return {"message": "Confirmado"}

    monkeypatch.setattr(ui.OllamaClient, "chat", chat)
    w.composer.setPlainText('Crea el archivo queued.txt con el texto literal: "hello"')
    w._enqueue_composer()
    w.composer.setPlainText("Redacta un prompt que mencione el archivo guardado.")
    w._enqueue_composer()
    wait_queue(app, lambda: bool(w._pending_change))
    assert not target.exists() and not verified and len(w.prompt_queue.waiting()) == 1
    w._resolve_change_preview(True)
    wait_queue(app, lambda: all(item["state"] == "done" for item in w.prompt_queue.items))
    assert len(verified) == 1 and "hello" in verified[0]


def test_prompt_queue_persists_pending_and_does_not_replay_running(tmp_path):
    from ChatQueue import PromptQueue

    workspace = Workspace(tmp_path / "LocalWorkspace")
    queue = PromptQueue(workspace)
    queue.add(["First", "Second"], chat_id="a" * 32)
    queue.begin(queue.waiting()[0], "a" * 32)
    reopened = PromptQueue(workspace)
    assert reopened.active is None and reopened.paused
    assert [item["state"] for item in reopened.items] == ["interrupted", "waiting"]
    assert reopened.waiting()[0]["prompt"] == "Second"

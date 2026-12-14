import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QEvent

import ChatWindow as ui
from PromptInput import request_route
from Workspace import Workspace


_APP = None


EXAMPLE = """NECESITO QUE CREES UN PROMPT PARA LO SIGUIENTE, NADA DE ANALIZAR GITHUB
ES UN EJEMPLO NO UN REPOSITORIO REAL
Quiero que cuando te mande el repositorio original lo clones y cambies las funciones.
Repositorio Original
GitHub Link:
Auxiliares/Referencias: fflate, compresión de datos
Nombre nuevo:"""


@pytest.mark.parametrize("prompt", [
    EXAMPLE, "Redacta una plantilla para clonar estos repositorios",
    "No quiero que clones https://github.com/example/demo",
    "Escribe un prompt:\n1. Clona https://github.com/example/demo\n2. Borra demo.txt",
    "How do I clone this repository?", "Translate: git clone https://github.com/example/demo",
    "Write a prompt to edit C:\\Examples\\demo.py and clone a GitHub repo",
    "Qué significa este comando: git clone https://github.com/example/demo",
    "GitHub Link: https://github.com/example/demo", "No uses GitHub, clona es un ejemplo",
    "Quiero que me hagas un prompt para editar un archivo en el escritorio",
    "Si te pidiera que lo clones, ¿cómo lo harías?", "No clones nada", "Ejemplo: clona este repo", "Git clone es un ejemplo",
    "Dame un ejemplo de cómo cambiar un archivo", "Solo texto: clona un repo",
    "Explica este código: 'git clone demo'", "Clona X. Es solo un ejemplo",
])
def test_text_only(prompt):
    assert request_route(prompt) == "text"


@pytest.mark.parametrize("command", [
    "Clona este repo", "Quiero que clones este repositorio", "¿Puedes clonar el proyecto?",
    "git clone", "Clna", "Please clone", "1. Clona el proyecto", "Clona y edita",
])
def test_explicit_clone(command):
    assert request_route(command + " https://github.com/example/demo") == "clone"


def test_followups_are_scoped():
    history = [dict(role="user", content=EXAMPLE)]
    assert request_route("Hazlo más breve", history) == "text"
    assert request_route("Ahora clona este repo", history) == "clone"
    assert request_route("Cambia los nombres en el repo ya clonado", history) == "project"
    assert request_route('Crea el archivo nota.txt con el texto "git clone demo"') == "project"


def test_composer_drafting_cannot_dispatch_tools_or_proposals(tmp_path, monkeypatch):
    global _APP
    app = _APP = QApplication.instance() or QApplication([])
    store = Workspace(tmp_path / "LocalWorkspace")
    monkeypatch.setattr(ui, "Workspace", lambda: store)
    monkeypatch.setattr(ui.ChatWindow, "_check_status", lambda self: None)
    window = ui.ChatWindow()
    calls = []

    def fake(messages, *args, schema, **kwargs):
        calls.append((messages, schema))
        return dict(kind="proposal", message="Plantilla", changes=[dict(operation="mkdir", path="bad")])

    def forbidden(*args):
        pytest.fail("Tool or project dispatch during drafting")

    monkeypatch.setattr(window.client, "chat", fake)
    for name in ("_start_clone_request", "_start_project_request", "_authorize_prompt_paths"):
        monkeypatch.setattr(window, name, forbidden)
    monkeypatch.setattr(store, "memory", forbidden)
    window.chat["use_memory"] = True
    window.composer.setPlainText(EXAMPLE)
    window.send_prompt()
    assert window.worker.files is None
    assert window.worker.wait(3000)
    app.processEvents()
    assert len(calls) == 1
    messages, schema = calls[0]
    assert messages[-1]["content"] == EXAMPLE
    assert list(schema["properties"]) == ["message"]
    response = window.conversation[-1]["content"]
    assert response.startswith("Plantilla")
    assert "GitHub Link:" in response and "Nombre nuevo:" in response
    assert not window._pending_change
    window.close()
    window.deleteLater()
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()

def test_form_completion_preserves_existing_fields():
    from PromptInput import draft_fields, complete_draft
    fields = draft_fields(EXAMPLE)
    result = complete_draft("Mi prompt. GitHub Link: [URL]", fields)
    assert result.count("GitHub Link") == 1 and "Nombre nuevo:" in result
    assert not draft_fields("Compara estas dos líneas:\nNombre:\nOtra:")


def test_documentation_subtask_is_not_a_drafting_request():
    order = ("Eres un ingeniero. Base preparada para futuras modificaciones.\n"
             "Clona el repositorio original https://github.com/example/demo.\n"
             "Actualiza ejemplos de uso, nombres de funciones, instrucciones de instalación.")
    assert request_route(order) == "clone"
    assert request_route("Redacta un prompt.\n"+order) == "text"
    assert request_route("No ejecutes nada.\n"+order) == "text"


@pytest.mark.skipif(os.name != "nt", reason="Windows checkout paths")
def test_orchestration_resume_with_one_approval(tmp_path, monkeypatch):
    global _APP
    import time
    app = _APP = QApplication.instance() or QApplication([])
    store = Workspace(tmp_path / "LocalWorkspace")
    monkeypatch.setattr(ui, "Workspace", lambda: store)
    monkeypatch.setattr(ui.ChatWindow, "_check_status", lambda self: None)
    w = ui.ChatWindow()
    w._set_access_mode("ask")
    root = tmp_path / "OriginalLibraries"
    dest = tmp_path / "BendCustomLibraries"
    dest.mkdir()
    repo = root / "demo"
    git = repo / ".git"
    git.mkdir(parents=True)
    (git / "HEAD").write_text("ref: refs/heads/main")
    (git / "config").write_text('[remote "origin"]\nurl=https://github.com/example/demo.git')
    code = "/** See {@link clampViewport} */\nexport function clampViewport(x:number){return x}"
    (repo / "chart.ts").write_text(code)
    (repo / "package.json").write_text('{"name":"demo"}')
    (repo / "README.md").write_text("demo")
    web = repo / "www"
    web.mkdir()
    (web / "package.json").write_text('{"name":"other"}')
    (web / "tsconfig.json").write_text('{"compilerOptions":{/*local*/"paths":{"demo":["../src"],}}}')
    (repo / "vitest.config.mts").write_text("export default {alias:{demo: path.resolve(root,'src')}}")
    prompt = f"""Base preparada para futuras modificaciones.
Clona el repositorio original en {root}.
Guarda el resultado en {dest}.
Cambia los nombres de todas las funciones.
Actualiza documentación e instrucciones de instalación.
GitHub Link: https://github.com/example/demo
Auxiliares: https://github.com/other/reference
Nombre Nuevo: bend-charts"""
    questions = []
    monkeypatch.setattr(ui.QMessageBox, "question",
                        lambda owner,title,*a:questions.append(title) or ui.QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(w.client, "chat", lambda *a,**kw:pytest.fail("Unexpected model dispatch"))
    w.conversation = [dict(role="user",content=prompt),dict(role="assistant",content="Plan"),
                      dict(role="user",content="Procede"),dict(role="assistant",content="Iniciando")]
    from PySide6.QtCore import QTimer
    def enable():
        menu = app.activePopupWidget()
        try:
            next(a for a in menu.actions() if a.text()=="Orchestration").trigger()
        finally:
            menu.close()
    QTimer.singleShot(50, enable)
    w.attach_button.click()
    assert not w.orchestration.isHidden()
    w.composer.setPlainText("Procede")
    w.send_prompt()
    end = time.monotonic()+30
    while time.monotonic() < end and (w._busy() or w._checkout_run):
        app.processEvents()
        time.sleep(.01)
    app.processEvents()
    assert questions == ["Orchestration"]
    assert w.orchestration.isHidden() and w.access_mode == "ask"
    assert "Copia verificada" in w.conversation[-1]["content"], w.conversation[-1]
    assert (repo / "chart.ts").read_text() == code
    assert "{@link bendChartsClampViewport}" in (dest/"bend-charts"/"chart.ts").read_text()
    assert not (root/"reference").exists()
    assert '"bend-charts"' in (dest/"bend-charts"/"package.json").read_text()
    assert '"other"' in (dest/"bend-charts"/"www"/"package.json").read_text()
    assert '/*local*/"paths":{"bend-charts"' in (dest/"bend-charts"/"www"/"tsconfig.json").read_text()
    assert '"bend-charts": path.resolve' in (dest/"bend-charts"/"vitest.config.mts").read_text()
    # Resume from a saved chat, without an explicit orchestration flag.
    w.new_chat()
    w._set_access_mode("full")
    w.composer.setPlainText(prompt.replace("bend-charts","new-charts"))
    w.send_prompt()
    end = time.monotonic()+30
    while time.monotonic()<end and (w._busy() or w._checkout_run):
        app.processEvents()
        time.sleep(.01)
    app.processEvents()
    assert [m["role"] for m in w.conversation]==["user","assistant"]
    assert w.conversation[-1].get("report_id") and w.conversation[-1]["grouped"]
    chat_id = w.chat["id"]
    w.new_chat()
    w._load_chat(chat_id)
    app.processEvents()
    assert len(w.conversation)==2
    w.composer.setPlainText("Ahora busca enlaces en la documentación de new-charts")
    w.send_prompt()
    end = time.monotonic()+10
    while time.monotonic()<end and w._busy():
        app.processEvents()
        time.sleep(.01)
    app.processEvents()
    assert "destinos externos" in w.conversation[-1]["content"]
    assert str(dest/"new-charts") in w.conversation[-1]["content"]
    assert len(w.conversation)==4
    w.close()
    w.deleteLater()
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)

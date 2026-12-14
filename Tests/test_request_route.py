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

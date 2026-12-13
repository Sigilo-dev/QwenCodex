import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import Documents
from FileOperations import FileAccessError
from OllamaClient import OllamaResponseError


PLAIN_PAGE = (
    "<!doctype html><html><head><style>p{color:navy}</style></head>"
    '<body><p id="details">Gush</p><a href="#details">Descubrir más</a>'
    '<a href="https://example.com">Más información</a></body></html>'
)
CART_PROMPT = (
    "Crea una landing page para una botella con carrito interactivo y botones para añadir y quitar. "
    "Usa JavaScript integrado y escribe en español."
)
CART_SCRIPT = """const add = document.getElementById('add');
const remove = document.querySelector('#remove');
const count = document.getElementById('count');
let quantity = 0;
add.addEventListener('click', () => { count.textContent = ++quantity; });
remove.addEventListener('click', () => { count.textContent = quantity = Math.max(0, quantity - 1); });"""


def cart_page(script=CART_SCRIPT, add='<button id="add">Añadir</button>'):
    return (
        '<!doctype html><html><head><style>button{padding:1rem}</style></head>'
        '<body><h1>Gush</h1><section aria-label="Carrito">' + add
        + '<button id="remove" disabled>Quitar</button><output id="count">0</output>'
        + f'</section><script>{script}</script></body></html>'
    )


class Worker:
    def __init__(self, responses, prompt="Crea una página web", *, compact=False):
        self.responses = iter(responses)
        self.prompt = prompt
        self.compact_documents = compact
        self.model = "synthetic"
        self.context_tokens = 8192
        self.calls = []
        self.contexts = []
        self.events = []
        self.diagnostics = []
        self.progress = SimpleNamespace(emit=self.events.append)
        self.diagnostic = SimpleNamespace(emit=self.diagnostics.append)
        self.client = SimpleNamespace(chat=self.chat)
        self.cancelled = False

    def chat(self, messages, model, context_tokens, *, document, on_progress):
        assert model == "synthetic" and document
        self.contexts.append(context_tokens)
        self.calls.append([message.copy() for message in messages])
        response = next(self.responses)
        if isinstance(response, Exception):
            raise response
        if callable(response):
            return response(self)
        return {"content": response, "_ollama": {"done_reason": "stop"}}

    def isInterruptionRequested(self):
        return self.cancelled


def limit(partial):
    return OllamaResponseError("Output budget reached.", "output_limit", {"done_reason": "length"},
                               partial_text=partial)


def test_prompt_selection_and_original_user_prompt():
    baseline = Worker([PLAIN_PAGE])
    compact = Worker([cart_page()], CART_PROMPT, compact=True)
    for worker, candidate in ((baseline, PLAIN_PAGE), (compact, cart_page())):
        result = Documents.generate_page(worker, Path("gush.html"))
        assert result == {"operation": "create", "path": "gush.html", "new_text": candidate}
        assert worker.calls[0][1] == {"role": "user", "content": worker.prompt}
        assert [row["code"] for row in worker.diagnostics] == ["complete"]
    assert baseline.calls[0][0]["content"] == Documents.DOCUMENT_GUIDANCE + Documents.ANCHOR_GUIDANCE
    assert compact.calls[0][0]["content"] == Documents.COMPACT_GUIDANCE
    assert "terminar el carrito" not in Documents.compact_guidance("Create an HTML page about maps")


def test_intact_length_response_drops_trailing_non_html():
    worker = Worker([limit(PLAIN_PAGE + "\nExplanation continued")])
    assert Documents.generate_page(worker, Path("gush.html"))["new_text"] == PLAIN_PAGE
    assert len(worker.calls) == 1
    assert [(row["code"], row["done_reason"]) for row in worker.diagnostics] == [
        ("output_limit", "length"), ("complete", "length"),
    ]


@pytest.mark.parametrize("partial", [PLAIN_PAGE + PLAIN_PAGE, PLAIN_PAGE + "<html", "<html><body>cut"])
def test_length_does_not_salvage_multiple_or_incomplete_pages(partial):
    worker = Worker([limit(partial), PLAIN_PAGE])
    assert Documents.generate_page(worker, Path("gush.html"))["new_text"] == PLAIN_PAGE
    assert len(worker.calls) == 2
    assert worker.calls[1][1] == worker.calls[0][1]
    assert Documents.TRUNCATION_GUIDANCE in worker.calls[1][0]["content"]
    assert worker.contexts == [8192, 16384]
    assert any("puede usar RAM" in text for text in worker.events)


def test_length_recovery_ignores_html_closure_inside_javascript():
    page = PLAIN_PAGE.replace("</body>", '<script>const marker = "</html>";</script></body>')
    worker = Worker([limit(page + "\nAdditional explanation")])
    assert Documents.generate_page(worker, Path("gush.html"))["new_text"] == page


def test_missing_terminal_event_never_uses_partial_text():
    error = OllamaResponseError("Incomplete stream.", "incomplete_stream", {"done_reason": None},
                                partial_text=PLAIN_PAGE)
    worker = Worker([error])
    with pytest.raises(OllamaResponseError, match="Incomplete"):
        Documents.generate_page(worker, Path("gush.html"))
    assert len(worker.calls) == 1


def test_never_attempts_a_third_generation():
    worker = Worker(["<html>", "<html>"])
    with pytest.raises(FileAccessError, match="Missing complete"):
        Documents.generate_page(worker, Path("gush.html"))
    assert len(worker.calls) == 2
    assert all(row["code"] != "complete" for row in worker.diagnostics)


def test_bounded_script_repair_preserves_every_html_byte_outside_script():
    candidate = cart_page("let = ;")
    patch = json.dumps({"replacement": CART_SCRIPT})
    worker = Worker([candidate, patch], CART_PROMPT)
    assert Documents.generate_page(worker, Path("gush.html"))["new_text"] == cart_page()
    assert len(worker.calls) == 2
    assert json.loads(worker.calls[1][1]["content"]) == {"script": "let = ;"}


def test_script_repair_cannot_replace_markup():
    worker = Worker([cart_page("let = ;"), '{"replacement":"</script><p>Rewrite</p><script>"}'], CART_PROMPT)
    with pytest.raises(FileAccessError, match="usable replacement"):
        Documents.generate_page(worker, Path("gush.html"))
    assert all(row["code"] != "complete" for row in worker.diagnostics)


def test_cart_keeps_normal_links_and_rejects_missing_initial_add():
    script = """
const toggle = document.getElementById('toggle');
const items = document.getElementById('items');
toggle.addEventListener('click', () => { items.hidden = false; });
items.addEventListener('click', (event) => {
  const action = event.target.closest('[data-action]');
  if (action && action.dataset.action === 'increase') return 1;
});
const afterItem = '<button data-action="increase">+</button>';
"""
    candidate = cart_page(script, '<a href="#details">Descubrir más</a>'
                          '<section id="details"><button id="toggle">Abrir carrito</button>'
                          '<div id="items"></div></section>')
    assert Documents.validate_page(candidate, "Crea una página informativa en HTML") == candidate
    worker = Worker([candidate], CART_PROMPT)
    with pytest.raises(FileAccessError, match="enabled Add control"):
        Documents.generate_page(worker, Path("gush.html"))
    assert len(worker.calls) == 1


@pytest.mark.parametrize("add", [
    '<button id="add" disabled>Añadir</button>',
    '<button id="add" aria-disabled="true">Añadir</button>',
    '<template><button id="add">Añadir</button></template>',
    '<button id="unused">Añadir</button>',
])
def test_cart_disallows_disabled_inert_or_unwired_add(add):
    with pytest.raises(FileAccessError, match="enabled Add control"):
        Documents.validate_page(cart_page(add=add), CART_PROMPT)


def test_cart_rejects_click_handlers_inside_uninvoked_function():
    with pytest.raises(FileAccessError, match="enabled Add control"):
        Documents.validate_page(cart_page(f"(function() {{ {CART_SCRIPT} }});"), CART_PROMPT)


def test_cart_accepts_delegated_remove_control_in_template():
    candidate = cart_page(
        """const add = document.getElementById('add');
const list = document.getElementById('list');
add.onclick = () => { list.innerHTML = \x60<button data-action="remove">Quitar</button>\x60; };
list.addEventListener('click', (event) => {
  if (event.target.closest('[data-action="remove"]')) list.replaceChildren();
});""",
        '<button id="add">Añadir</button><div id="list"></div>',
    ).replace('<button id="remove" disabled>Quitar</button>', '')
    assert Documents.validate_page(candidate, CART_PROMPT) == candidate


@pytest.mark.parametrize("response", [PLAIN_PAGE, limit(PLAIN_PAGE)])
def test_abort_between_response_and_validation(response):
    def cancel(worker):
        worker.cancelled = True
        if isinstance(response, Exception):
            raise response
        return {"content": response, "_ollama": {}}

    worker = Worker([cancel])
    with pytest.raises(FileAccessError, match="Cancelado"):
        Documents.generate_page(worker, Path("gush.html"))
    assert all(row["code"] != "complete" for row in worker.diagnostics)



def test_booking_starts_with_larger_window_and_escalates_only_once():
    worker = Worker([limit("<html>"), PLAIN_PAGE],
                    "Crea una página web con una interfaz de agendado de citas.")
    Documents.generate_page(worker, Path("agenda.html"))
    assert worker.contexts == [16384, 32768]

import io
import json
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication
import ChatWindow as ui
from FileOperations import FileOperations
from OllamaClient import OllamaClient
from Workspace import Workspace, MODEL


def test_limits_from_architecture_and_live_placement(monkeypatch):
    client = OllamaClient()
    def query(req, timeout):
        if req.full_url.endswith("/show"):
            assert json.loads(req.data)["model"] == MODEL
            return io.BytesIO(b'{"model_info":{"general.architecture":"qwen35","qwen35.context_length":262144}}')
        return io.BytesIO(json.dumps({"models":[dict(name=MODEL, context_length=16384,
                                                     size=8, size_vram=8)]}).encode())
    monkeypatch.setattr(client.opener, "open", query)
    assert client.model_context(MODEL) == 262144
    client.allocation(MODEL)
    assert client.active_context == 16384


@pytest.mark.parametrize("prompt", ["No borres LICENSE", "Borra el texto en LICENSE",
                                    "Crea otro LICENSE", "Borra otra/LICENSe", "Remove comments from LICENSE"])
def test_indirect_or_negative_reference_is_not_authorization(tmp_path, prompt):
    f = FileOperations()
    f.set_working_root(tmp_path)
    (tmp_path / "LICENSE").write_text("protected")
    assert not f.deletion_snapshots(prompt, [tmp_path])


def test_verify_unambiguous_names_before_inference(tmp_path):
    f = FileOperations()
    f.set_working_root(tmp_path)
    first = tmp_path / "LICENSE"
    second = tmp_path / "other" / "LICENSE"
    second.parent.mkdir()
    first.write_text("a")
    second.write_text("b")
    assert not f.deletion_snapshots("Borra LICENSE", [tmp_path])
    verified = f.deletion_snapshots(f"Borra {first}", [tmp_path])
    assert set(verified) == {first}
    keep, skipped = f.filter_deletions([dict(operation="delete", path=str(second))], verified)
    assert not keep and skipped == ["LICENSE"]


@pytest.mark.parametrize("failure", [True, False])
def test_tokens_even_on_validation_failure_and_preserving_unrequested_deletes(tmp_path, monkeypatch, failure):
    app = QApplication.instance() or QApplication([])
    store = Workspace(tmp_path / "LocalWorkspace")
    monkeypatch.setattr(ui, "Workspace", lambda: store)
    monkeypatch.setattr(ui.ChatWindow, "_check_status", lambda self: None)
    window = ui.ChatWindow()
    root = store.projects_dir
    docs = root / "docs"
    original = root / "LICENSE"
    original.write_text("protected")
    window._context_status(262144, 8192)
    dialog = ui.SettingsDialog(MODEL, 8, 8192, window)
    assert dialog.context_spin.maximum() == 262144
    dialog.close()
    def chat(*a, **kw):
        changes = [dict(operation="delete", path=str(original)),
                   dict(operation="mkdir", path=str(docs)),
                   dict(operation="create", path=str(docs / "new.md"), new_text="ok")]
        if failure:
            changes = [dict(operation="replace", path=str(original), old_text="wrong", new_text="change")]
        return dict(kind="proposal", changes=changes, message="Draft",
                    _ollama=dict(prompt_eval_count=1921, eval_count=79))
    monkeypatch.setattr(window.client, "chat", chat)
    window.composer.setPlainText("Crea la carpeta docs y el archivo new.md")
    window.send_prompt()
    until = time.monotonic()+8
    previews = 0
    while window._busy() and time.monotonic() < until:
        app.processEvents()
        if window._pending_change:
            previews += 1
            assert not window._pending_change[0].deleted_files
            window._resolve_change_preview(True)
        time.sleep(.01)
    app.processEvents()
    assert not window._busy()
    assert original.read_text() == "protected"
    assert "2,000 tokens" in window.context_label.text()
    assert "Activo 8,192" in window.context_label.text()
    assert "Máximo 262,144" in window.context_label.text()
    if not failure:
        assert previews == 2 and (docs/"new.md").read_text() == "ok"
        assert "Conservé LICENSE" in str(window.conversation)
    else:
        final = window.conversation[-1]["content"]
        assert "No apliqué el parche" in final and "LICENSE" in final
        assert "no aparece" in final and original.read_text() == "protected"
        assert not docs.exists() and previews == 0
    first = window.chat["id"]
    window.new_chat()
    assert "Última consulta —" in window.context_label.text()
    window._load_chat(first)
    assert "2,000 tokens" in window.context_label.text()
    window.close()
    app.processEvents()

def test_one_creation_only_retry_and_no_delete(tmp_path):
    files = FileOperations()
    files.set_working_root(tmp_path)
    original = tmp_path / "LICENSE"
    original.write_text("keep me")
    requests = []
    class Client:
        def chat(self, *args, schema, **kwargs):
            requests.append(schema)
            changes = [dict(operation="delete", path=str(original))]
            if len(requests) == 2:
                changes.append(dict(operation="mkdir", path=str(tmp_path / "folder")))
            return dict(kind="proposal", changes=changes, message="draft")

    worker = ui.ProjectTaskWorker(Client(), files, "Crea folder y conserva los originales", [], [], "local", 8192)
    results = []
    worker.completed.connect(results.append)
    worker.run()
    assert len(requests) == 2
    assert requests[1]["properties"]["changes"]["items"]["properties"]["operation"]["enum"] == ["create", "mkdir"]
    assert results[0]["_plan"].directory_operation["operation"] == "mkdir"
    assert "LICENSE" in results[0]["_preserved"]
    assert original.read_text() == "keep me"



def test_context_facts_and_experimental_options_are_per_chat(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    store = Workspace(tmp_path / "LocalWorkspace")
    monkeypatch.setattr(ui, "Workspace", lambda: store)
    monkeypatch.setattr(ui.ChatWindow, "_check_status", lambda self: None)
    window = ui.ChatWindow()
    first = window.chat["id"]
    window._set_inference_profile(True, True)
    window._context_status(262144, 16384)
    window.composer.setPlainText("abcdabcd")
    assert "Activo 16,384" in window.context_label.text()
    assert "Borrador ~2" in window.context_label.text()
    assert "Ventana solicitada 8,192" in window.context_label.toolTip()
    assert window.client.mtp_enabled
    window.new_chat()
    assert window._inference_profile() == (False, False)
    assert not window.client.mtp_enabled
    window._load_chat(first)
    assert window._inference_profile() == (True, True)
    assert window.client.mtp_enabled
    assert "mtp_enabled" not in store.state.get("settings", {})
    assert "_inference_profiles" not in window.chat
    window.close()
    app.processEvents()

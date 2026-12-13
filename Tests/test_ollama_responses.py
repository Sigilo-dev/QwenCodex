import json

import pytest

from OllamaClient import OllamaClient, OllamaResponseError
from ChatWindow import ProjectTaskWorker
from FileOperations import FileOperations


class Response:
    def __init__(self, events):
        self.lines = [json.dumps(event).encode() + b"\n" for event in events]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def __iter__(self):
        return iter(self.lines)


class Opener:
    def __init__(self, events):
        self.events = events
        self.body = None

    def open(self, request, timeout):
        self.body = json.loads(request.data)
        return Response(self.events)


def client_with(raw, *, reason="stop", complete=True):
    client = OllamaClient()
    events = [{"message": {"content": raw, "thinking": "private reasoning must not be displayed"}}]
    if complete:
        events.append({"done": True, "done_reason": reason, "eval_count": 100, "prompt_eval_count": 200})
    client.opener = Opener(events)
    return client


def test_structured_request_streams_public_message_without_thinking():
    client = client_with('{"kind":"reply","message":"Listo","changes":[]}')
    text, progress = [], []
    schema = {"type": "object"}
    result = client.chat([], "local", 8192, text.append, schema=schema, on_progress=progress.append)
    assert "".join(text) == "Listo"
    assert all("private reasoning" not in value for value in text + progress)
    assert client.opener.body["format"] == schema
    assert client.opener.body["think"] is False
    assert result["_ollama"]["done_reason"] == "stop"


def test_token_limit_rejects_even_a_syntactically_complete_partial_plan():
    client = client_with('{"kind":"proposal","message":"partial","changes":[]}', reason="length")
    with pytest.raises(OllamaResponseError) as error:
        client.chat([], "local", 8192)
    assert error.value.code == "output_limit"
    assert "límite" in str(error.value)


def test_stream_without_final_event_is_not_accepted():
    with pytest.raises(OllamaResponseError) as error:
        client_with('{"message":"complete-looking"}', complete=False).chat([], "local", 8192)
    assert error.value.code == "incomplete_stream"


def test_malformed_json_reports_metadata_without_logging_content():
    with pytest.raises(OllamaResponseError) as error:
        client_with('{"message":"sensitive data", "changes":[').chat([], "local", 8192)
    assert error.value.code == "invalid_json"
    assert "sensitive data" not in str(error.value)
    assert "sensitive data" not in json.dumps(error.value.metadata)


def test_worker_retries_once_and_prepares_local_bulk_diff_without_writing(tmp_path):
    path = tmp_path / "sample.py"
    path.write_text("OldName()\n")
    files = FileOperations()
    files.set_working_root(tmp_path)

    class Client:
        calls = 0

        def chat(self, *args, **kwargs):
            self.calls += 1
            assert kwargs["schema"]["type"] == "object"
            kwargs["on_progress"]("Generando propuesta")
            if self.calls == 1:
                raise OllamaResponseError("incomplete", "output_limit", {"done_reason": "length"})
            return {"kind": "proposal", "message": "Renombrado literal", "changes": [{
                "operation": "replace_all", "path": str(tmp_path), "old_text": "OldName", "new_text": "NewName", "whole_word": True,
            }]}

    client = Client()
    worker = ProjectTaskWorker(client, files, "Reemplaza OldName por NewName de forma literal", [], [], "local", 8192)
    results, errors, resets, progress = [], [], [], []
    worker.completed.connect(results.append)
    worker.failed.connect(errors.append)
    worker.reset_text.connect(lambda: resets.append(True))
    worker.progress.connect(progress.append)
    worker.run()
    assert not errors and client.calls == 2 and resets == [True]
    assert results[0]["_plan"].bulk
    assert path.read_text() == "OldName()\n"
    assert any("Validating" in value for value in progress)


def test_worker_stops_after_second_malformed_response(tmp_path):
    files = FileOperations()
    files.set_working_root(tmp_path)

    class Client:
        calls = 0

        def chat(self, *args, **kwargs):
            self.calls += 1
            raise OllamaResponseError("No se obtuvo JSON válido", "invalid_json", {})

    client = Client()
    worker = ProjectTaskWorker(client, files, "Hola", [], [], "local", 8192)
    results, errors = [], []
    worker.completed.connect(results.append)
    worker.failed.connect(errors.append)
    worker.run()
    assert client.calls == 2 and not results and errors


def test_worker_binds_delete_to_python_snapshot_and_accepts_sentence_punctuation(tmp_path):
    path = tmp_path / "unused.py"
    path.write_bytes(b"# original\n")
    files = FileOperations()
    files.set_working_root(tmp_path)

    class Client:
        def chat(self, *args, **kwargs):
            return {"kind": "proposal", "message": "Eliminar archivo nombrado", "changes": [{"operation": "delete", "path": str(path)}]}

    worker = ProjectTaskWorker(Client(), files, "Borra unused.py.", [], [], "local", 8192)
    results, errors = [], []
    worker.completed.connect(results.append)
    worker.failed.connect(errors.append)
    worker.run()
    assert not errors and results[0]["_plan"].deleted_files == (path,)
    assert path.exists()


def test_worker_rejects_delete_if_file_changed_during_inference(tmp_path):
    path = tmp_path / "unused.py"
    path.write_bytes(b"# original\n")
    files = FileOperations()
    files.set_working_root(tmp_path)

    class Client:
        def chat(self, *args, **kwargs):
            path.write_bytes(b"# external change\n")
            return {"kind": "proposal", "message": "Eliminar", "changes": [{"operation": "delete", "path": str(path)}]}

    worker = ProjectTaskWorker(Client(), files, "Borra unused.py.", [], [], "local", 8192)
    results, errors = [], []
    worker.completed.connect(results.append)
    worker.failed.connect(errors.append)
    worker.run()
    assert not results and errors and path.read_bytes() == b"# external change\n"

def test_device_placement_uses_runtime_metrics():
    from OllamaClient import allocation_label
    assert allocation_label(dict(size=10, size_vram=10))[0] == "GPU 100%"
    assert allocation_label(dict(size=10, size_vram=7))[0] == "GPU 70%"
    assert allocation_label(dict(size=10, size_vram=0))[0] == "CPU"
    assert allocation_label(dict(size=0, size_vram=0))[0] == ""



def test_opt_in_mtp_is_a_request_option_and_disabling_omits_it():
    client = client_with('{"message":"Listo"}')
    client.mtp_enabled = True
    result = client.chat([], "local", 8192)
    assert client.opener.body["options"]["draft_num_predict"] == 3
    assert result["_ollama"]["mtp"] == "requested"
    assert result["_ollama"]["requested_context"] == 8192

    client.mtp_enabled = False
    client.chat([], "local", 8192)
    assert "draft_num_predict" not in client.opener.body["options"]


def test_mtp_falls_back_on_explicit_rejection_before_any_output():
    from io import BytesIO
    from urllib.error import HTTPError

    client = client_with('{"message":"Listo"}')
    good = client.opener
    attempts = []

    def open_chat(request, timeout):
        attempts.append(json.loads(request.data)["options"])
        if len(attempts) == 1:
            raise HTTPError(request.full_url, 400, "Bad request", {},
                            BytesIO(b'{"error":"unknown option draft_num_predict"}'))
        return good.open(request, timeout)

    client.mtp_enabled = True
    client.opener = type("Opener", (), {"open": staticmethod(open_chat)})()
    progress = []
    result = client.chat([], "local", 8192, on_progress=progress.append)
    assert len(attempts) == 2 and attempts[0]["draft_num_predict"] == 3
    assert "draft_num_predict" not in attempts[1]
    assert result["_ollama"]["mtp"] == "fallback"
    assert any("rechazó MTP" in item for item in progress)
    client.chat([], "local", 8192)
    assert len(attempts) == 3 and "draft_num_predict" not in attempts[-1]


def test_mtp_does_not_retry_a_stream_that_started_generating():
    from OllamaClient import OllamaError

    client = client_with("")
    client.mtp_enabled = True
    client.opener = Opener([{"message": {"content": "draft"}},
                            {"error": "draft-mtp not supported"}])
    calls = []
    original = client.opener.open

    def open_chat(*args, **kwargs):
        calls.append(True)
        return original(*args, **kwargs)

    client.opener.open = open_chat
    with pytest.raises(OllamaError, match="not supported"):
        client.chat([], "local", 8192)
    assert len(calls) == 1


def test_only_a_document_with_terminal_length_exposes_text_for_validation():
    html = "<html><body>Done</body></html>"
    with pytest.raises(OllamaResponseError) as caught:
        client_with(html, reason="length").chat([], "local", 8192, document=True)
    assert caught.value.code == "output_limit"
    assert caught.value.partial_text == html
    assert html not in str(caught.value.metadata)
    with pytest.raises(OllamaResponseError) as incomplete:
        client_with(html, complete=False).chat([], "local", 8192, document=True)
    assert incomplete.value.partial_text == ""



def test_literal_file_creation_stages_verified_bytes_without_inference(tmp_path):
    files = FileOperations()
    files.set_working_root(tmp_path)

    class UnusedClient:
        def chat(self, *args, **kwargs):
            pytest.fail("Literal creation should use the user's exact bytes.")

    worker = ProjectTaskWorker(
        UnusedClient(), files,
        "Crea el archivo qbench-note.txt en la carpeta de trabajo con una sola línea que diga QBench 0.5.0.",
        [], [], "local", 8192,
    )
    results, errors = [], []
    worker.completed.connect(results.append)
    worker.failed.connect(errors.append)
    worker.run()
    target = tmp_path / "qbench-note.txt"
    assert not errors and not target.exists()
    plan = results[0]["_plan"]
    assert plan.after == {target: b"QBench 0.5.0\n"}
    assert plan.exclusive_creations == (target,)


def test_wrong_file_type_is_corrected_once_before_preview(tmp_path):
    files = FileOperations()
    files.set_working_root(tmp_path)

    class Client:
        calls = 0

        def chat(self, *args, **kwargs):
            self.calls += 1
            operations = kwargs["schema"]["properties"]["changes"]["items"]["properties"]["operation"]["enum"]
            assert operations == ["create"]
            change = {"operation": "mkdir" if self.calls == 1 else "create",
                      "path": "note.txt", "new_text": "hello"}
            return {"kind": "proposal", "message": "Create", "changes": [change]}

    client = Client()
    worker = ProjectTaskWorker(client, files, "Crea el archivo note.txt", [], [], "local", 8192)
    results, errors = [], []
    worker.completed.connect(results.append)
    worker.failed.connect(errors.append)
    worker.run()
    target = tmp_path / "note.txt"
    assert not errors and client.calls == 2 and not target.exists()
    assert results[0]["_plan"].after == {target: b"hello"}



def test_cancel_during_response_read_reports_a_stopped_request():
    from OllamaClient import OllamaError

    client = OllamaClient()

    class ClosingResponse(Response):
        def __iter__(self):
            client.cancelled.set()
            raise AttributeError("buffer closed while reading")

    client.opener.open = lambda request, timeout: ClosingResponse([])
    with pytest.raises(OllamaError, match="detenida por el usuario"):
        client.chat([], "local", 8192, document=True)
    assert client.response is None



def test_local_thinking_is_delivered_separately_and_not_saved():
    client = client_with('{"message":"OK"}')
    traces = []
    client.on_thinking = traces.append
    result = client.chat([], "local", 16384)
    assert client.opener.body["think"] is True
    assert client.opener.body["options"]["num_predict"] == 8192
    assert traces == ["private reasoning must not be displayed"]
    assert "private reasoning" not in str(result)


def test_thinking_rejection_falls_back_before_generating():
    client = client_with('{"message":"OK"}')
    original = client.opener.open
    calls = []

    def opened(request, timeout):
        thinking = json.loads(request.data)["think"]
        calls.append(thinking)
        if thinking:
            return Response([{"error": "model does not support thinking"}])
        return original(request, timeout)

    client.opener.open = opened
    client.on_thinking = lambda text: pytest.fail("No thinking output was expected.")
    assert client.chat([], "local", 8192)["message"] == "OK"
    assert calls == [True, False]


def test_stalled_thinking_retries_once_without_thinking():
    client = client_with('{"message":"OK"}')
    original = client.opener.open
    calls = []
    def opened(request, timeout):
        calls.append(json.loads(request.data)["think"])
        if len(calls) == 1:
            return Response([{"message": {"thinking": "repeat this sentence again " * 30}}])
        return original(request, timeout)
    client.opener.open = opened
    client.on_thinking = lambda text: None
    assert client.chat([], "local", 8192)["message"] == "OK"
    assert calls == [True, False]


def test_long_edit_planning_reserves_a_direct_attempt():
    client = client_with('{"edits":[]}')
    original = client.opener.open
    calls = []
    def opened(request, timeout):
        calls.append(json.loads(request.data)["think"])
        if len(calls) == 1:
            return Response([{"message": {"thinking": " ".join(map(str, range(1600)))}}])
        return original(request, timeout)
    client.opener.open = opened
    client.on_thinking = lambda text: None
    assert client.chat([], "local", 8192, schema={"properties":{"edits":{}}})["edits"] == []
    assert calls == [True, False]

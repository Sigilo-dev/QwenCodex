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

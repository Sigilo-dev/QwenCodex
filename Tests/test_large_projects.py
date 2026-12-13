import os
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

import ChatWindow as ui
from ChangeHistory import ChangeHistory
from FileOperations import FileOperations, FileAccessError, parse_prompt_paths
from TaskLedger import TaskLedger, TaskBlockWorker
from Workspace import Workspace


class Reviewer:
    def chat(self, messages, *args, **kwargs):
        return {"summary": "Usos revisados", "uncertainties": []}


def test_large_global_rename_is_bounded_and_all_batches_are_reversible(tmp_path):
    store = Workspace(tmp_path / "LocalWorkspace")
    root = store.projects_dir / "large"
    root.mkdir()
    originals = {}
    for index in range(231):
        path = root / f"file{index:04}.ts"
        originals[path] = b"pretext Pretext PRETEXT pretextSuffix\r\n"
        path.write_bytes(originals[path])
    (root / "node_modules").mkdir()
    excluded = root / "node_modules" / "external.ts"
    excluded.write_bytes(b"Pretext")
    files = FileOperations()
    files.set_working_root(root)
    chat = store.new_chat(str(root))
    ledger = TaskLedger.create(store, chat["id"], "Reemplaza todo pretext por BendTextFlow sin dejar rastro", [root])
    ledger.set_operations([{"operation": "replace_all", "path": str(root), "old_text": "pretext",
                           "new_text": "BendTextFlow", "whole_word": False, "ignore_case": True}], files)
    assert len(ledger.state["units"]) == 10
    assert all(len(unit["scopes"]) <= 25 for unit in ledger.state["units"])
    history = ChangeHistory(store.versions_dir)
    while ledger.current():
        worker = TaskBlockWorker(ledger, files, Reviewer(), "local", 8192, "Revisión")
        ready, errors = [], []
        worker.completed.connect(ready.append)
        worker.failed.connect(errors.append)
        worker.run()
        assert not errors, errors
        plan = ready[0]["_plan"]
        assert 0 < len(plan.after) <= 25
        ledger.applying()
        files.apply_changes(plan, history)
        ledger.complete_current(files, history)
    assert ledger.state["status"] == "completed"
    assert all(path.read_bytes() == b"BendTextFlow BendTextFlow BendTextFlow BendTextFlowSuffix\r\n" for path in originals)
    assert excluded.read_bytes() == b"Pretext"
    assert len(history.entries) == 10
    files.undo(history)
    assert not history.can_undo  # All ten batches form one recoverable operation.
    assert all(path.read_bytes() == content for path, content in originals.items())


def test_zero_exact_matches_reports_case_variants_and_authoritative_path(tmp_path):
    root = tmp_path / "ruta con espacios"
    root.mkdir()
    (root / "module.ts").write_text("Pretext PRETEXT\n", encoding="utf-8")
    files = FileOperations()
    files.set_working_root(tmp_path)
    prompt = f'Quita todo lo que diga pretext en el path "{root}", dejalo todo como "BendTextFlow".'
    assert parse_prompt_paths(prompt) == [str(root)]
    context = files.build_context(prompt, [root], 4000)
    assert "0 exact occurrence(s)" in context and "2 ignoring case" in context
    assert str(root) in context and "TASK SCOPE" in context
    assert "No encontré" not in context


def test_large_ndjson_is_a_separate_reversible_batch(tmp_path):
    store = Workspace(tmp_path / "LocalWorkspace")
    root = store.projects_dir
    path = root / "large.ndjson"
    original = b'{"padding":"' + b'x' * 4_100_000 + b'"}\n{"value":"Pretext"}\n'
    path.write_bytes(original)
    (root / "small.sh").write_bytes(b"echo Pretext\n")
    files = FileOperations()
    files.set_working_root(root)
    ledger = TaskLedger.create(store, store.new_chat()["id"], "pretext por BendTextFlow", [root])
    ledger.set_operations([{"operation": "replace_all", "path": str(root), "old_text": "pretext",
                           "new_text": "BendTextFlow", "ignore_case": True}], files)
    assert len(ledger.state["units"]) == 2
    assert all(len(unit["scopes"]) == 1 for unit in ledger.state["units"])
    history = ChangeHistory(store.versions_dir)
    while ledger.current():
        worker = TaskBlockWorker(ledger, files, Reviewer(), "local", 8192, "Revisión")
        ready, errors = [], []
        worker.completed.connect(ready.append)
        worker.failed.connect(errors.append)
        worker.run()
        assert not errors
        ledger.applying()
        files.apply_changes(ready[0]["_plan"], history)
        ledger.complete_current(files, history)
    assert path.read_bytes() == original.replace(b"Pretext", b"BendTextFlow")
    files.undo(history)
    assert not history.can_undo
    assert path.read_bytes() == original


def test_data_sampling_limits_model_context_but_replaces_every_record(tmp_path):
    store = Workspace(tmp_path / "LocalWorkspace")
    root = store.projects_dir
    path = root / "records.jsonl"
    original = b'{"name":"Pretext"}\n' * 1200
    path.write_bytes(original)
    files = FileOperations()
    files.set_working_root(root)
    ledger = TaskLedger.create(store, store.new_chat()["id"], "pretext por BendTextFlow", [root])
    ledger.set_operations([{"operation": "replace_all", "path": str(root), "old_text": "pretext",
                           "new_text": "BendTextFlow", "ignore_case": True}], files)
    worker = TaskBlockWorker(ledger, files, Reviewer(), "local", 8192, "Revisión")
    ready, errors = [], []
    worker.completed.connect(ready.append)
    worker.failed.connect(errors.append)
    worker.run()
    assert not errors
    assert ledger.current()["sampled_files"][str(path)] == 1200
    assert len(ledger.current()["reviews"]) <= 3
    assert ready[0]["_plan"].after[path].count(b"BendTextFlow") == 1200
    assert "Qwen received up to 3 samples" in ledger.md_path.read_text(encoding="utf-8")


def test_inventory_exceeds_old_function_limit_and_keeps_complete_disk_index(tmp_path):
    store = Workspace(tmp_path / "LocalWorkspace")
    root = store.projects_dir
    (root / "many.py").write_text("".join(f"def f{index}():\n    pass\n" for index in range(5105)))
    files = FileOperations()
    files.set_working_root(root)
    ledger = TaskLedger.create(store, store.new_chat()["id"], "Analiza funciones", [root])
    ledger.inventory(files, lambda _: None, lambda: False)
    assert ledger.state["inventory"]["definitions"] == 5105
    assert len(ledger.state["functions"]) == 5000
    assert sum(1 for _ in (ledger.folder / "Functions.jsonl").open(encoding="utf-8")) == 5105
    ledger.state["units"] = [{"kind": "rename_symbol", "old": "f5104", "status": "pending", "reviews": []}]
    assert "Definition found: f5104" in ledger.digest()


def test_inventory_accepts_more_than_10000_files_without_loading_a_project(tmp_path):
    store = Workspace(tmp_path / "LocalWorkspace")
    class Files:
        def iter_files(self, roots):
            return (store.projects_dir / f"file{index}.ts" for index in range(10005))
        def read_bytes(self, path):
            return b"const value = 1;\n"
    ledger = TaskLedger.create(store, store.new_chat()["id"], "Inventario", [store.projects_dir])
    ledger.inventory(Files(), lambda _: None, lambda: False)
    assert ledger.state["inventory"]["files"] == 10005


def test_long_lines_and_more_than_100_context_windows_do_not_block(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    path = root / "long.ts"
    path.write_text(("Old " * 3000 + "\n") * 40)
    store = Workspace(tmp_path / "LocalWorkspace")
    files = FileOperations()
    files.set_working_root(root)
    ledger = TaskLedger.create(store, store.new_chat()["id"], "Old por New", [root])
    ledger.set_operations([{"operation": "replace_all", "path": str(root), "old_text": "Old", "new_text": "New"}], files)
    worker = TaskBlockWorker(ledger, files, Reviewer(), "local", 8192, "Revisión")
    inputs, seen = {}, set()
    count = 0
    for block, _ in worker.review_chunks([path], ledger.pattern(ledger.current()), inputs, seen, 3):
        assert len(block) <= 4000
        count += 1
    assert count > 100 and seen == {path}


def test_new_matching_file_prevents_a_false_completed_status(tmp_path):
    store = Workspace(tmp_path / "LocalWorkspace")
    root = store.projects_dir
    (root / "one.ts").write_text("Old()")
    files = FileOperations()
    files.set_working_root(root)
    ledger = TaskLedger.create(store, store.new_chat()["id"], "Old por New", [root])
    ledger.set_operations([{"operation": "replace_all", "path": str(root), "old_text": "Old", "new_text": "New"}], files)
    worker = TaskBlockWorker(ledger, files, Reviewer(), "local", 8192, "Revisión")
    results = []
    worker.completed.connect(results.append)
    worker.run()
    plan = results[0]["_plan"]
    history = ChangeHistory(store.versions_dir)
    ledger.applying()
    files.apply_changes(plan, history)
    (root / "late.ts").write_text("Old()")
    with pytest.raises(FileAccessError, match="1 matches"):
        ledger.complete_current(files, history)
    assert ledger.state["status"] == "paused"


def wait_for(window, app):
    deadline = time.monotonic() + 8
    while window._busy() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(.005)
    assert not window._busy()


def test_full_access_uses_prompt_folder_and_new_chat_clears_all_context(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    store = Workspace(tmp_path / "LocalWorkspace")
    root = tmp_path / "external con espacios"
    root.mkdir()
    path = root / "module.ts"
    path.write_text("Pretext PRETEXT\n")
    monkeypatch.setattr(ui, "Workspace", lambda: store)
    monkeypatch.setattr(ui.ChatWindow, "_check_status", lambda self: None)
    monkeypatch.setattr(ui.QMessageBox, "question", lambda *a, **kw: pytest.fail("Full access must use the explicitly selected task path without a dialog"))
    window = ui.ChatWindow()
    window._set_access_mode("full")
    window.chunk_tasks = False  # Global operations must still get mandatory bounded batches.
    calls = []
    class Client:
        def chat(self, messages, *args, **kwargs):
            calls.append(messages)
            if "summary" in kwargs["schema"]["properties"]:
                return {"summary": "Usos", "uncertainties": []}
            if "Solo saluda" in messages[-1]["content"]:
                return {"kind": "reply", "message": "Hola", "changes": []}
            return {"kind": "proposal", "message": "Renombrado", "changes": [{"operation": "replace_all", "path": str(root),
                     "old_text": "pretext", "new_text": "BendTextFlow", "whole_word": False, "ignore_case": True}]}
    window.client = Client()
    store.set_memory(str(root), "MARCA_ANTERIOR_PRIVADA")
    window.chat["use_memory"] = True
    window.composer.setPlainText(f'Quita todo lo que diga pretext en "{root}" y déjalo como "BendTextFlow". Todas sus referencias.')
    window.send_prompt()
    wait_for(window, app)
    assert path.read_text() == "BendTextFlow BendTextFlow\n"
    assert window.files.working_root == root and len(window.history.entries) == 1
    assert not window._pending_change
    previous_client = window.client
    window.new_chat()
    assert window.client is not previous_client and not window.conversation
    assert not window.active_task and window.current_message is None
    assert "Última consulta —" in window.context_label.text() and not window.chat["use_memory"]
    window.client = Client()
    window.composer.setPlainText("Solo saluda")
    window.send_prompt()
    wait_for(window, app)
    request = calls[-1]
    assert len(request) == 2 and "MARCA_ANTERIOR_PRIVADA" not in str(request)
    assert "Quita todo" not in str(request) and "BendTextFlow" not in request[-1]["content"]
    assert store.state["settings"]["access_mode"] == "full"
    window.close()
    app.processEvents()


def test_full_mode_clones_in_its_selected_scope_without_repeated_approval(tmp_path, monkeypatch):
    from PySide6.QtCore import QObject, Signal
    from GitHubClone import GitHubRepository
    app = QApplication.instance() or QApplication([])
    store = Workspace(tmp_path / "LocalWorkspace")
    monkeypatch.setattr(ui, "Workspace", lambda: store)
    monkeypatch.setattr(ui.ChatWindow, "_check_status", lambda self: None)
    monkeypatch.setattr(ui.CloneConfirmationDialog, "exec", lambda *args: pytest.fail("Unexpected clone approval in full mode"))
    class Clone(QObject):
        progress = Signal(str)
        finished_cloning = Signal(list, list)
        finished = Signal()
        def __init__(self, root, repos, parent):
            super().__init__(parent)
            self.root, self.repos = root, repos
        def start(self):
            paths = []
            for repo in self.repos:
                target = self.root / repo.name
                (target / ".git").mkdir(parents=True)
                (target / ".git" / "HEAD").write_text("ref: refs/heads/main")
                (target / ".git" / "config").write_text('[remote "origin"]\nurl = ' + repo.url)
                paths.append(str(target))
            self.finished_cloning.emit(paths, [])
            self.finished.emit()
        def isRunning(self):
            return False
    monkeypatch.setattr(ui, "GitHubCloneWorker", Clone)
    window = ui.ChatWindow()
    window._set_access_mode("full")
    window._confirm_clone_request("Clona https://github.com/example/repo", store.projects_dir,
                                  [GitHubRepository("https://github.com/example/repo.git", "repo")], False)
    assert (store.projects_dir / "repo").is_dir() and not window._busy()
    assert window.files.working_root == store.projects_dir / "repo"
    window._start_clone_request(f'Clona https://github.com/example/repo en "{window.files.working_root}"')
    assert not (window.files.working_root / "repo").exists()
    window.close()
    app.processEvents()


def test_proposal_cannot_escape_the_current_task_into_another_authorized_folder(tmp_path):
    root = tmp_path / "target"
    other = tmp_path / "other"
    root.mkdir()
    other.mkdir()
    files = FileOperations()
    files.set_working_root(other)
    files.authorize_root(root)
    class Client:
        def chat(self, *args, **kwargs):
            return {"kind": "proposal", "message": "Crear", "changes": [
                {"operation": "create", "path": str(other / "outside.py"), "new_text": "unwanted"}]}
    worker = ui.ProjectTaskWorker(Client(), files, "Trabaja solo en esta carpeta", [str(root)], [], "local", 8192)
    errors = []
    worker.failed.connect(errors.append)
    worker.run()
    assert errors and "outside this task's declared scope" in errors[0]
    assert not (other / "outside.py").exists()

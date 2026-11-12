from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from FileOperations import FileOperations, FileAccessError, decode_text
from ChangeHistory import ChangeHistory
from RepositoryIntelligence import RepositoryIndex, CodeSearch, ContextManager, analyze
from LanguageServer import workspace_patches, position_offset


def fixture(tmp_path):
    root = tmp_path / "repo with spaces Ñ"
    root.mkdir()
    files = FileOperations()
    files.set_working_root(root)
    files.repository_enabled = True
    files.repository_storage = tmp_path / "cache"
    return root, files


def test_incremental_index_symbols_imports_and_removed_entries(tmp_path):
    root, files = fixture(tmp_path)
    path = root / "links.py"
    path.write_text("from util import helper\nclass Links:\n    def download(self, key):\n        return helper(key)\n", encoding="utf-8")
    (root / "util.py").write_text("def helper(value):\n    return value\n")
    index = files.repository_index()
    assert index.sync()["updated"] == 2
    records = {p.name: meta for p, _, meta in index.records()}
    assert {s["name"] for s in records["links.py"]["symbols"]} == {"Links", "download"}
    assert records["links.py"]["imports"]
    assert any(call["target_text"] == "helper" and call["source_scope"] == ["Links", "download"] for call in records["links.py"]["calls"])
    assert any(r["name"] == "helper" and not r["declaration"] for r in records["links.py"]["references"])
    assert index.sync()["updated"] == 0
    path.write_text("def newer():\n    return 2\n")
    assert index.sync()["updated"] == 1
    assert [s["name"] for p, _, m in index.records() if p == path for s in m["symbols"]] == ["newer"]
    path.unlink()
    index.sync()
    assert all(p != path for p, _, _ in index.records())


@pytest.mark.parametrize("name,text,expected", [
    ("x.ts", "import { other } from './util';\nexport function build(x: string) { return other(x); }", "build"),
    ("x.tsx", "export const Card = () => <div/>;", "Card"),
    ("x.js", "class A { run(x) { return x; } }", "run"),
    ("x.cpp", "int sum(int a, int b) { return a + b; }", "sum"),
])
def test_bundled_grammars(name, text, expected):
    metadata = analyze(Path(name), text)
    assert metadata["parser"] == "tree-sitter"
    assert not metadata["syntax_errors"]
    assert expected in {s["name"] for s in metadata["symbols"]}


def test_retrieval_budget_fallback_and_permission_revocation(tmp_path, monkeypatch):
    root, files = fixture(tmp_path)
    target = root / "download.py"
    target.write_text("def download_link(key):\n    return '/files/' + key\n")
    (root / "other.txt").write_text("Unrelated")
    index = files.repository_index()
    monkeypatch.setattr(index, "_fts", lambda db: False)
    snapshots = {}
    result = index.context("download_link", 1800, snapshots)
    assert len(result) <= 1800 and "def download_link" in result
    assert target in snapshots
    search = CodeSearch(files)
    search.rg = None
    assert search.search(["download_link"], [root])[0]["path"] == str(target)
    if CodeSearch(files).rg:
        assert CodeSearch(files).search(["download_link"], [root])[0]["path"] == str(target)
    files.authorized_roots.clear()
    with pytest.raises(FileAccessError):
        index.status()


def test_cancelled_scan_rolls_back_and_excluded_data_is_not_indexed(tmp_path):
    root, files = fixture(tmp_path)
    for index in range(5):
        (root / f"a{index}.py").write_text(f"def f{index}():\n    pass\n")
    excluded = root / "node_modules"
    excluded.mkdir()
    (excluded / "hidden.py").write_text("def secret(): pass")
    index = files.repository_index()
    assert index.sync()["files"] == 5
    before = list(index.records())
    calls = []
    def cancel():
        calls.append(1)
        return len(calls) > 2
    with pytest.raises(FileAccessError, match="cancelled"):
        index.sync(cancelled=cancel)
    assert list(index.records()) == before


def test_symbol_edit_is_disambiguated_and_preserves_bom_crlf(tmp_path):
    root, files = fixture(tmp_path)
    path = root / "módulo.py"
    original = b"\xef\xbb\xbfclass A:\r\n    def same(self):\r\n        return 1\r\nclass B:\r\n    def same(self):\r\n        return 2\r\n"
    path.write_bytes(original)
    operation = {"operation": "edit_symbol", "path": str(path), "symbol": "same", "old_text": "def same(self):\n        return 1", "new_text": "def first(self):\n        return 1"}
    with pytest.raises(FileAccessError, match="ambiguous"):
        files.prepare_changes([operation])
    operation["line"] = 2
    plan = files.prepare_changes([operation])
    history = ChangeHistory(tmp_path / "versions")
    files.apply_changes(plan, history)
    assert path.read_bytes() == original.replace(b"def same(self):\r\n        return 1", b"def first(self):\r\n        return 1")
    assert "def same(self):" in decode_text(path.read_bytes()).text
    files.undo(history)
    assert path.read_bytes() == original


def test_structural_edits_syntax_errors_and_optional_semantics(tmp_path, monkeypatch):
    root, files = fixture(tmp_path)
    path = root / "a.py"
    path.write_text("def f():\n    return old(1)\n")
    item = {"operation": "structural_replace", "path": str(path), "node_type": "call", "old_text": "old(1)", "new_text": "new(1)", "expected_count": 1}
    plan = files.prepare_changes([item])
    assert b"new(1)" in plan.after[path]
    with pytest.raises(FileAccessError, match="syntax"):
        files.prepare_changes([{**item, "new_text": "new("}])
    monkeypatch.setattr("LanguageServer.available_server", lambda suffix: None)
    with pytest.raises(FileAccessError, match="Semantic rename is unavailable"):
        files.prepare_changes([{"operation": "semantic_rename", "path": str(path), "line": 1, "character": 4, "new_name": "renamed"}])
    assert "old(1)" in path.read_text()


def test_lsp_workspace_edits_are_versioned_and_utf16_safe(tmp_path):
    root, files = fixture(tmp_path)
    path = root / "x.py"
    raw = '# 😀\nold()\n'.encode()
    path.write_bytes(raw)
    uri = "file:///snapshot/x.py"
    edit = {"changes": {uri: [{"range": {"start": {"line": 1, "character": 0}, "end": {"line": 1, "character": 3}}, "newText": "new"}]}}
    patches = workspace_patches(files, edit, {uri: (path, raw)})
    assert "new()" in patches[0]["new_text"]
    assert position_offset("😀x\n", {"line": 0, "character": 2}) == 1
    with pytest.raises(FileAccessError):
        position_offset("😀x", {"line": 0, "character": 1})
    with pytest.raises(FileAccessError, match="outside"):
        workspace_patches(files, edit, {})
    path.write_text("different")
    with pytest.raises(FileAccessError, match="changed"):
        workspace_patches(files, edit, {uri: (path, raw)})


def test_logical_undo_is_durable_after_partial_restore(tmp_path):
    root, files = fixture(tmp_path)
    originals = {}
    history = ChangeHistory(tmp_path / "versions")
    for name in ("a.py", "b.py"):
        path = root / name
        originals[path] = b"old()\n"
        path.write_bytes(originals[path])
        plan = files.prepare_changes([{"operation": "replace", "path": str(path), "old_text": "old", "new_text": "new"}])
        plan.operation_id = "logical-task"
        files.apply_changes(plan, history)
    def interrupted(before, after):
        path = next(iter(before))
        path.write_bytes(before[path])
        raise OSError("simulated interruption")
    with pytest.raises(OSError):
        history.undo(interrupted)
    reloaded = ChangeHistory(tmp_path / "versions")
    assert reloaded.pending
    reloaded.recover(files)
    assert all(path.read_bytes() == raw for path, raw in originals.items())
    assert not reloaded.can_undo


def test_context_compaction_never_silently_drops_user_constraints():
    history = [{"role": "user", "content": "Keep API compatibility"}, {"role": "assistant", "content": "verbose " * 100}, {"role": "user", "content": "Only edit x.py"}]
    result = ContextManager.compact(history, 60)
    assert [r["content"] for r in result if r["role"] == "user"] == [history[0]["content"], history[2]["content"]]
    with pytest.raises(FileAccessError, match="requirements"):
        ContextManager.compact(history, 5)


def test_progressive_retrieval_and_scope_validation(tmp_path):
    from PySide6.QtWidgets import QApplication
    from ChatWindow import ProjectTaskWorker
    app = QApplication.instance() or QApplication([])
    root, files = fixture(tmp_path)
    path = root / "download.py"
    path.write_text("def make_link(key):\n    return '/download/' + key\n")
    calls = []
    class Client:
        def chat(self, messages, *args, **kwargs):
            calls.append(messages[-1]["content"])
            if len(calls) == 1:
                return {"kind": "inspect", "message": "Reading definition", "changes": [], "requests": [{"action": "read_symbol", "path": str(path), "symbol": "make_link"}]}
            return {"kind": "reply", "message": "make_link builds the URL.", "changes": []}
    worker = ProjectTaskWorker(Client(), files, "Which function builds download links?", [str(root)], [], "local", 8192)
    ready, errors = [], []
    worker.completed.connect(ready.append)
    worker.failed.connect(errors.append)
    worker.run()
    assert not errors and ready[0]["kind"] == "reply"
    assert len(calls) == 2 and "1: def make_link" in calls[-1]
    from RepositoryIntelligence import inspect_requests
    outside = tmp_path / "outside.py"
    outside.write_text("secret")
    files.authorize_root(tmp_path)
    with pytest.raises(FileAccessError, match="scope"):
        inspect_requests(files, [root], [{"action": "read_section", "path": str(outside)}], 1000, {}, lambda x: None, lambda: False)


def test_index_runs_on_worker_while_qt_event_loop_remains_responsive(tmp_path):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    from ChatWindow import RepositoryMaintenanceWorker
    app = QApplication.instance() or QApplication([])
    root, files = fixture(tmp_path)
    for i in range(120):
        (root / f"f{i}.py").write_text(f"def function{i}():\n    return {i}\n" * 3)
    ticks = []
    timer = QTimer()
    timer.setInterval(1)
    timer.timeout.connect(lambda: ticks.append(1))
    timer.start()
    worker = RepositoryMaintenanceWorker(files, "Rebuild Index")
    worker.start()
    deadline = time.monotonic() + 15
    while worker.isRunning() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.002)
    timer.stop()
    assert worker.wait(1000) and ticks
    assert files.repository_index().status()["files"] == 120


def test_optional_server_never_starts_without_task_approval(tmp_path, monkeypatch):
    root, files = fixture(tmp_path)
    path = root / "a.py"
    path.write_text("def old(): pass\n")
    monkeypatch.setattr("LanguageServer.available_server", lambda suffix: str(tmp_path / "pylsp.exe"))
    monkeypatch.setattr("LanguageServer.subprocess.Popen", lambda *a, **k: pytest.fail("No unapproved process may start"))
    with pytest.raises(FileAccessError, match="approval"):
        files.prepare_changes([{"operation": "semantic_rename", "path": str(path), "line": 1, "character": 4, "new_name": "new"}])


def test_new_collisions_denied_entries_and_execution_scope(tmp_path, monkeypatch):
    root, files = fixture(tmp_path)
    path = root / "names.py"
    path.write_text("def first(): pass\ndef second(): pass\n")
    with pytest.raises(FileAccessError, match="duplicate declaration"):
        files.prepare_changes([{"operation": "replace", "path": str(path), "old_text": "first", "new_text": "second"}])
    index = files.repository_index()
    index.sync()
    path.write_text("def changed(): pass\n")
    original_read = files.read_bytes
    monkeypatch.setattr(files, "read_bytes", lambda p: (_ for _ in ()).throw(PermissionError("fixture denied")))
    assert index.sync()["skipped"] == 1
    assert list(index.records()) == []
    monkeypatch.setattr(files, "read_bytes", original_read)
    plan = files.prepare_changes([{"operation": "replace", "path": str(path), "old_text": "changed", "new_text": "updated"}])
    scoped = root / "subfolder"
    scoped.mkdir()
    plan.task_scopes = (scoped,)
    with pytest.raises(FileAccessError, match="scope"):
        files.apply_changes(plan, ChangeHistory(tmp_path / "versions"))
    assert "changed" in path.read_text()


def test_concurrent_edit_during_batch_is_preserved_while_own_writes_roll_back(tmp_path, monkeypatch):
    root, files = fixture(tmp_path)
    first, second = root / "first.py", root / "second.py"
    first.write_bytes(b"old()\n")
    second.write_bytes(b"old()\n")
    plan = files.prepare_changes([{"operation": "replace_all", "path": str(root), "old_text": "old", "new_text": "new"}])
    history = ChangeHistory(tmp_path / "versions")
    original_write = files._atomic_write
    def concurrent(path, data):
        original_write(path, data)
        if path == first:
            second.write_bytes(b"external_change()\n")
    monkeypatch.setattr(files, "_atomic_write", concurrent)
    with pytest.raises(FileAccessError, match="Concurrent edit"):
        files.apply_changes(plan, history)
    assert first.read_bytes() == b"old()\n"
    assert second.read_bytes() == b"external_change()\n"
    assert not history.pending


def test_semantic_request_cannot_be_silently_replaced_by_literal_plan(tmp_path):
    from PySide6.QtWidgets import QApplication
    from ChatWindow import ProjectTaskWorker
    app = QApplication.instance() or QApplication([])
    root, files = fixture(tmp_path)
    path = root / "x.py"
    path.write_text("def old(): pass\n")
    class Client:
        def chat(self, *args, **kwargs):
            return {"kind": "proposal", "message": "Rename", "changes": [{"operation": "replace_all", "path": str(root), "old_text": "old", "new_text": "new"}]}
    worker = ProjectTaskWorker(Client(), files, "Rename the function old to new and update its references", [str(root)], [], "local", 8192)
    ready, errors = [], []
    worker.completed.connect(ready.append)
    worker.failed.connect(errors.append)
    worker.run()
    assert not ready and "symbol binding" in errors[0]
    assert path.read_text() == "def old(): pass\n"


def test_file_move_identifies_reference_candidates_without_claiming_rewrite(tmp_path):
    root, files = fixture(tmp_path)
    source = root / "helper.py"
    source.write_text("def helper(): pass\n")
    importer = root / "main.py"
    importer.write_text("from helper import helper\n")
    plan = files.prepare_changes([{"operation": "move", "path": str(source), "destination": str(root / "renamed.py")}])
    assert any(str(importer) in value for value in plan.validation["reference_review"])
    assert importer not in plan.after

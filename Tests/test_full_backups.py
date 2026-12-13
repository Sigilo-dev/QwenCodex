import pytest

from ChangeHistory import ChangeHistory
from FileOperations import FileOperations


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "work"
    root.mkdir()
    files = FileOperations()
    files.set_working_root(root)
    files.full_access = True
    return root, files, ChangeHistory(tmp_path / "versions")


@pytest.mark.parametrize("operation", ["create", "copy", "rename", "move"])
def test_overwrite_and_restore(project, operation):
    root, files, history = project
    source, dest = root / "one.xyz", root / "two.xyz"
    source.write_bytes(b"\x00\xff")
    dest.write_bytes(b"old")
    item = (dict(operation="create", path=str(dest), new_text="new") if operation == "create"
            else dict(operation=operation, path=str(source), destination=str(dest)))
    files.apply_changes(files.prepare_changes([item]), history)
    assert dest.read_bytes() == (b"new" if operation == "create" else b"\x00\xff")
    files.undo(history)
    assert dest.read_bytes() == b"old"
    assert source.read_bytes() == b"\x00\xff"


def test_backup_failure_preserves_file(project, monkeypatch):
    root, files, history = project
    target = root / "notes.txt"
    target.write_bytes(b"old")
    plan = files.prepare_changes([dict(operation="create", path=str(target), new_text="new")])
    monkeypatch.setattr(FileOperations, "_atomic_write", staticmethod(lambda p, data: p.write_bytes(b"bad")))
    with pytest.raises(RuntimeError, match="verification"):
        files.apply_changes(plan, history)
    assert target.read_bytes() == b"old"


@pytest.mark.parametrize("op", ["delete", "copy"])
def test_repository_tree(project, op):
    root, files, history = project
    folder, dest = root / "old", root / "new"
    (folder / ".git").mkdir(parents=True)
    (folder / ".git/HEAD").write_bytes(b"test")
    item = dict(operation=op, path=str(folder))
    if op == "copy":
        item["destination"] = str(dest)
    files.apply_changes(files.prepare_changes([item]), history)
    assert folder.exists() == (op == "copy")
    assert dest.exists() == (op == "copy")
    files.undo(history)
    assert (folder / ".git/HEAD").read_bytes() == b"test"
    assert not dest.exists()


def test_category_and_missing_parents(project):
    root, files, history = project
    old = root / "unused.bin"
    old.write_bytes(b"test")
    new = root / "sub/a/new.txt"
    delete = dict(operation="delete", path=str(old))
    assert not files.filter_deletions([delete], {}, "no borres los archivos")[0]
    assert not files.filter_deletions([delete], {}, "elimina el texto")[0]
    assert not files.filter_deletions([delete], {}, "quita todo lo que diga demo")[0]
    changes, skipped = files.filter_deletions([delete, dict(operation="create", path=str(new), new_text="yes")],
                                             {}, "borra los binarios y crea el nuevo archivo")
    assert not skipped
    for batch in files.full_access_batches(changes):
        files.apply_changes(files.prepare_changes(batch), history)
    assert new.read_bytes() == b"yes" and not old.exists()
    while history.can_undo:
        files.undo(history)
    assert old.read_bytes() == b"test" and not new.parent.exists()


@pytest.mark.parametrize("blocks", [False, True])
def test_full_mode_automatic_batches(tmp_path, monkeypatch, blocks):
    import time
    from PySide6.QtWidgets import QApplication
    import ChatWindow as ui
    from Workspace import Workspace
    app = QApplication.instance() or QApplication([])
    store = Workspace(tmp_path / "LocalWorkspace")
    monkeypatch.setattr(ui, "Workspace", lambda: store)
    monkeypatch.setattr(ui.ChatWindow, "_check_status", lambda self: None)
    window = ui.ChatWindow()
    window._set_access_mode("full")
    window.chunk_tasks = blocks
    root = store.projects_dir
    original = root / "README.md"
    original.write_text("old")
    new = root / "one/two/new.md"
    changes = [dict(operation="delete", path=str(original)),
               dict(operation="create", path=str(new), new_text="ok")]
    if blocks:
        source = root / "module.py"
        source.write_text("a = 1")
        changes.insert(1, dict(operation="mkdir", path=str(new.parent)))
        changes.insert(2, dict(operation="copy", path=str(source), destination=str(new.parent / source.name)))
    monkeypatch.setattr(window.client, "chat", lambda *a, **kw: dict(
        kind="proposal", changes=changes, message="Create and clean"))
    window.composer.setPlainText("Borra los documentos viejos y crea one/two/new.md con referencias")
    window.send_prompt()
    until = time.monotonic() + 8
    while window._busy() and time.monotonic() < until:
        app.processEvents()
        assert not window._pending_change
        time.sleep(.01)
    app.processEvents()
    assert not window._busy()
    assert new.exists() and not original.exists(), str(window.conversation)
    if blocks:
        assert (new.parent / source.name).read_text() == "a = 1"
    while window.history.can_undo:
        window.files.undo(window.history)
    assert not new.parent.exists()
    assert original.read_text() == "old"
    window.close()

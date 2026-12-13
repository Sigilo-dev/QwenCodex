from pathlib import Path

import pytest

from ChangeHistory import ChangeHistory
from FileOperations import FileAccessError, FileOperations, parse_file_creation_intent


def make_service(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    files = FileOperations()
    files.set_working_root(project)
    history = ChangeHistory(tmp_path / "history")
    return project, files, history


@pytest.mark.parametrize(("prompt", "path", "content"), [
    ("Crea el archivo qbench-note.txt en la carpeta de trabajo con una sola línea que diga QBench 0.5.0.",
     "qbench-note.txt", "QBench 0.5.0\n"),
    ('Crea el archivo "mis notas.txt" con una sola línea que diga «Versión 2.».',
     "mis notas.txt", "Versión 2.\n"),
    ("Create the file README with a single line that says 'Sample.'.",
     "README", "Sample.\n"),
    ("Create a file called NOTICE with the literal text 'Keep these spaces  '.",
     "NOTICE", "Keep these spaces  "),
    ("Crea el archivo nota.txt en la carpeta de trabajo.",
     "nota.txt", None),
    ("Crea el archivo summary.md con un resumen del proyecto.",
     "summary.md", None),
])
def test_explicit_file_intent(prompt, path, content):
    intent = parse_file_creation_intent(prompt)
    assert intent is not None
    assert intent.path == path
    assert intent.literal_text == content


@pytest.mark.parametrize("prompt", [
    "Crea la carpeta config.d.",
    "No crees el archivo nota.txt.",
    "Crea el archivo nota.txt y crea la carpeta datos.",
    "Crea el archivo nota.txt con una sola línea que diga Uno y luego crea otro archivo.",
    'Create the file README with the text "Hi" and create "second".',
    "Create the file ../../outside.txt.",
    "Create the file note.txt:stream.",
    "Create the file NUL.txt.",
])
def test_no_literal_dispatch_for_other_requests(prompt):
    assert parse_file_creation_intent(prompt) is None


def test_rejects_wrong_kind_target_or_literal_before_preview(tmp_path):
    root, files, history = make_service(tmp_path)
    intent = parse_file_creation_intent("Crea el archivo nota.txt con una sola línea que diga Hola.")
    change = intent.as_change()
    for invalid in [
        {"operation": "mkdir", "path": "nota.txt"},
        {**change, "path": "otro.txt"},
        {**change, "new_text": "Adiós\n"},
    ]:
        with pytest.raises(FileAccessError):
            files.validate_file_creation_intent(intent, [invalid])
    assert not list(root.iterdir())
    assert not history.entries


def test_literal_file_uses_history_and_undo(tmp_path):
    root, files, history = make_service(tmp_path)
    intent = parse_file_creation_intent(
        "Crea el archivo qbench-note.txt en la carpeta de trabajo con una sola línea que diga QBench 0.5.0."
    )
    change = intent.as_change()
    files.validate_file_creation_intent(intent, [change])
    plan = files.prepare_changes([change], "Create note")
    assert files.apply_changes(plan, history) == {root / "qbench-note.txt": b"QBench 0.5.0\n"}
    target = root / "qbench-note.txt"
    assert target.is_file() and files.creation_verified(change)
    assert ChangeHistory(history.storage_dir).can_undo
    assert files.undo(history) == "Create note"
    assert not target.exists()


def test_dotted_folder_stays_a_folder(tmp_path):
    root, files, history = make_service(tmp_path)
    change = {"operation": "mkdir", "path": "config.d"}
    plan = files.prepare_changes([change], "Create folder")
    files.apply_changes(plan, history)
    assert (root / "config.d").is_dir() and files.creation_verified(change)
    assert files.undo(history) == "Create folder"
    assert not (root / "config.d").exists()


def test_explicit_path_does_not_create_outside_authorized_folder(tmp_path):
    _, files, history = make_service(tmp_path)
    outside = tmp_path / "outside.txt"
    intent = parse_file_creation_intent(f'Create the file "{outside}" with the text "Outside".')
    change = intent.as_change()
    files.validate_file_creation_intent(intent, [change])
    with pytest.raises(FileAccessError, match="outside authorized"):
        files.prepare_changes([change])
    assert not outside.exists() and not history.entries


def test_directory_appearing_during_backup_is_preserved(tmp_path, monkeypatch):
    root, files, history = make_service(tmp_path)
    target = root / "note.txt"
    plan = files.prepare_changes([{"operation": "create", "path": "note.txt", "new_text": "Hello"}])
    stage = history.stage

    def stage_with_concurrent_folder(*args):
        entry = stage(*args)
        target.mkdir()
        return entry

    monkeypatch.setattr(history, "stage", stage_with_concurrent_folder)
    with pytest.raises(FileAccessError, match="changed while it was being backed up"):
        files.apply_changes(plan, history)
    assert target.is_dir()
    assert history.entries[0]["state"] == "rolled_back"
    assert not history.can_undo and not history.pending


def test_failed_postcondition_rolls_back_the_batch(tmp_path, monkeypatch):
    root, files, history = make_service(tmp_path)
    first, second = root / "first.txt", root / "second.txt"
    plan = files.prepare_changes([
        {"operation": "create", "path": first.name, "new_text": "First"},
        {"operation": "create", "path": second.name, "new_text": "Second"},
    ])
    write = files._atomic_write

    def write_first_only(path: Path, data: bytes):
        if path != second:
            write(path, data)

    monkeypatch.setattr(files, "_atomic_write", write_first_only)
    with pytest.raises(FileAccessError, match="file type or content failed verification"):
        files.apply_changes(plan, history)
    assert not first.exists() and not second.exists()
    assert history.entries[0]["state"] == "rolled_back"
    assert not history.can_undo and not history.pending


def test_exclusive_create_preserves_existing_file_in_full_access(tmp_path):
    root, files, history = make_service(tmp_path)
    files.full_access = True
    target = root / "note.txt"
    target.write_bytes(b"existing")
    change = {"operation": "create", "path": target.name, "new_text": "new"}
    with pytest.raises(FileAccessError, match="will not be overwritten"):
        files.prepare_changes([{**change, "exclusive_create": True}])
    assert target.read_bytes() == b"existing"
    assert not history.entries

    plan = files.prepare_changes([change])
    files.apply_changes(plan, history)
    assert target.read_bytes() == b"new"
    files.undo(history)
    assert target.read_bytes() == b"existing"


def test_exclusive_create_never_replaces_file_that_appears_during_publish(tmp_path, monkeypatch):
    root, files, history = make_service(tmp_path)
    files.full_access = True
    target = root / "note.txt"
    change = {"operation": "create", "path": target.name, "new_text": "new", "exclusive_create": True}
    plan = files.prepare_changes([change])
    atomic_write = files._atomic_write

    def concurrently_create(path, data, **kwargs):
        path.write_bytes(b"concurrent")
        atomic_write(path, data, **kwargs)

    monkeypatch.setattr(files, "_atomic_write", concurrently_create)
    with pytest.raises(FileAccessError, match="will not be overwritten"):
        files.apply_changes(plan, history)
    assert target.read_bytes() == b"concurrent"
    assert history.entries[0]["state"] == "rolled_back"
    assert not history.can_undo and not history.pending

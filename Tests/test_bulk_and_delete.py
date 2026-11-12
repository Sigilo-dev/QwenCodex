import pytest

from ChangeHistory import ChangeHistory
from FileOperations import FileOperations, FileAccessError, sha256


def setup(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    files = FileOperations()
    files.set_working_root(root)
    return root, files, ChangeHistory(tmp_path / "versions")


def test_bulk_symbol_rename_preserves_larger_identifiers_encoding_and_undo(tmp_path):
    root, files, history = setup(tmp_path)
    one, two = root / "one.ts", root / "two.py"
    one.write_bytes(b"OldName(); LongerOldName(); OldNameSuffix();\r\n")
    two.write_bytes(b"\xef\xbb\xbfOldName()\r\n")
    plan = files.prepare_changes([{"operation": "replace_all", "path": str(root), "old_text": "OldName", "new_text": "NewName", "whole_word": True}])
    assert one.read_bytes().startswith(b"OldName")
    files.apply_changes(plan, history)
    assert one.read_bytes() == b"NewName(); LongerOldName(); OldNameSuffix();\r\n"
    assert two.read_bytes() == b"\xef\xbb\xbfNewName()\r\n"
    files.undo(ChangeHistory(history.storage_dir))
    assert two.read_bytes() == b"\xef\xbb\xbfOldName()\r\n"


def test_bulk_replace_and_delete_named_plaintext_file_are_one_reversible_batch(tmp_path):
    root, files, history = setup(tmp_path)
    code, license = root / "sample.ts", root / "LICENSE"
    code.write_text("OldName()\n")
    license.write_bytes(b"OldName original terms\n")
    original = license.read_bytes()
    plan = files.prepare_changes([
        {"operation": "replace_all", "path": str(root), "old_text": "OldName", "new_text": "NewName", "whole_word": False},
        {"operation": "delete", "path": str(license), "expected_sha256": sha256(original)},
    ])
    assert plan.deleted_files == (license,) and plan.bulk
    files.apply_changes(plan, history)
    assert not license.exists() and code.read_text() == "NewName()\n"
    files.undo(ChangeHistory(history.storage_dir))
    assert license.read_bytes() == original and code.read_text() == "OldName()\n"


def test_delete_rejects_wrong_hash_and_external_path(tmp_path):
    root, files, history = setup(tmp_path)
    path = root / "unused.py"
    path.write_bytes(b"keep")
    with pytest.raises(FileAccessError, match="SHA256"):
        files.prepare_changes([{"operation": "delete", "path": str(path), "expected_sha256": "0" * 64}])
    with pytest.raises(FileAccessError, match="outside"):
        files.prepare_changes([{"operation": "delete", "path": str(tmp_path / "outside.py"), "expected_sha256": "0" * 64}])
    assert path.read_bytes() == b"keep" and not history.entries


def test_sequential_edits_to_same_file_accumulate(tmp_path):
    root, files, history = setup(tmp_path)
    path = root / "sample.py"
    path.write_text("first")
    plan = files.prepare_changes([
        {"operation": "replace", "path": str(path), "old_text": "first", "new_text": "second"},
        {"operation": "replace", "path": str(path), "old_text": "second", "new_text": "third"},
    ])
    files.apply_changes(plan, history)
    assert path.read_text() == "third"


def test_context_reports_bulk_inventory_and_named_file_hash(tmp_path):
    root, files, _ = setup(tmp_path)
    path = root / "LICENSE"
    path.write_bytes(b"OldName")
    context = files.build_context("Renombra la función OldName por NewName y borra LICENSE", [root])
    assert sha256(path.read_bytes()) in context
    assert "replace_all" in context and str(path) in context

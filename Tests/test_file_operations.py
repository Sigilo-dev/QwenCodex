from pathlib import Path

import pytest

from ChangeHistory import ChangeHistory
from FileOperations import FileAccessError, FileOperations, parse_prompt_paths


def make_service(tmp_path: Path):
    root = tmp_path / "workspace"
    root.mkdir()
    service = FileOperations()
    service.set_working_root(root)
    history = ChangeHistory(tmp_path / "history")
    return root, service, history


def test_replace_preview_apply_and_persistent_undo(tmp_path):
    root, service, history = make_service(tmp_path)
    source = root / "module.py"
    source.write_bytes(b"getUserData()\r\ngetUserData()\r\n")

    plan = service.prepare_changes([{
        "operation": "replace",
        "path": str(source),
        "old_text": "getUserData",
        "new_text": "FetchUserData",
        "expected_count": 2,
    }], "Renombrado")

    assert "FetchUserData" in plan.diffs[source]
    service.apply_changes(plan, history)
    assert source.read_bytes() == b"FetchUserData()\r\nFetchUserData()\r\n"

    reopened_history = ChangeHistory(tmp_path / "history")
    assert reopened_history.can_undo
    assert service.undo(reopened_history) == "Renombrado"
    assert source.read_bytes() == b"getUserData()\r\ngetUserData()\r\n"


def test_preserves_bom_encoding_and_line_endings(tmp_path):
    root, service, history = make_service(tmp_path)
    source = root / "bom.py"
    source.write_bytes(b"\xef\xbb\xbfvalue = 'caf\xc3\xa9'\r\n")
    plan = service.prepare_changes([{
        "operation": "replace",
        "path": str(source),
        "old_text": "café",
        "new_text": "té",
        "expected_count": 1,
    }])
    service.apply_changes(plan, history)
    assert source.read_bytes() == b"\xef\xbb\xbfvalue = 't\xc3\xa9'\r\n"


def test_preserves_legacy_text_encoding(tmp_path):
    root, service, history = make_service(tmp_path)
    source = root / "legacy.txt"
    source.write_bytes(b"caf\xe9\r\n")
    plan = service.prepare_changes([{
        "operation": "replace",
        "path": str(source),
        "old_text": "café",
        "new_text": "olé",
        "expected_count": 1,
    }])
    service.apply_changes(plan, history)
    assert source.read_bytes() == b"ol\xe9\r\n"


def test_rejects_path_outside_authorized_root(tmp_path):
    root, service, _ = make_service(tmp_path)
    outside = tmp_path / "outside.py"
    outside.write_text("secret = 1\n", encoding="utf-8")

    with pytest.raises(FileAccessError, match="outside"):
        service.prepare_changes([{
            "operation": "replace",
            "path": str(outside),
            "old_text": "secret",
            "new_text": "public",
            "expected_count": 1,
        }])


def test_detects_file_changed_after_preview(tmp_path):
    root, service, history = make_service(tmp_path)
    source = root / "sample.txt"
    source.write_text("before\n", encoding="utf-8")
    plan = service.prepare_changes([{
        "operation": "replace",
        "path": str(source),
        "old_text": "before",
        "new_text": "after",
        "expected_count": 1,
    }])
    source.write_text("changed elsewhere\n", encoding="utf-8")

    with pytest.raises(FileAccessError, match="changed"):
        service.apply_changes(plan, history)


def test_move_is_previewed_and_reversible(tmp_path):
    root, service, history = make_service(tmp_path)
    source = root / "old.txt"
    destination = root / "new.txt"
    source.write_text("keep this\n", encoding="utf-8")
    plan = service.prepare_changes([{
        "operation": "move",
        "path": str(source),
        "destination": str(destination),
    }])
    service.apply_changes(plan, history)
    assert not source.exists()
    assert destination.read_text(encoding="utf-8") == "keep this\n"

    service.undo(history)
    assert source.read_text(encoding="utf-8") == "keep this\n"
    assert not destination.exists()


def test_undo_requires_reauthorizing_folder_after_restart(tmp_path):
    root, service, history = make_service(tmp_path)
    source = root / "module.py"
    source.write_text("before\n", encoding="utf-8")
    plan = service.prepare_changes([{
        "operation": "replace",
        "path": str(source),
        "old_text": "before",
        "new_text": "after",
        "expected_count": 1,
    }])
    service.apply_changes(plan, history)

    fresh_service = FileOperations()
    with pytest.raises(FileAccessError, match="outside"):
        fresh_service.undo(ChangeHistory(tmp_path / "history"))
    assert source.read_text(encoding="utf-8") == "after\n"

    fresh_service.set_working_root(root)
    fresh_service.undo(ChangeHistory(tmp_path / "history"))
    assert source.read_text(encoding="utf-8") == "before\n"


def test_create_is_confirmable_and_reversible(tmp_path):
    root, service, history = make_service(tmp_path)
    created = root / "new_module.ts"
    plan = service.prepare_changes([{
        "operation": "create",
        "path": str(created),
        "new_text": "export const ready = true;\n",
    }])
    assert "ready" in plan.diffs[created]
    service.apply_changes(plan, history)
    assert created.read_text(encoding="utf-8") == "export const ready = true;\n"
    service.undo(history)
    assert not created.exists()


def test_excludes_default_build_folders(tmp_path):
    root, service, _ = make_service(tmp_path)
    (root / "src").mkdir()
    (root / "src" / "ok.py").write_text("visible", encoding="utf-8")
    (root / "node_modules").mkdir()
    (root / "node_modules" / "hidden.py").write_text("hidden", encoding="utf-8")

    assert [path.name for path in service.iter_files()] == ["ok.py"]


def test_recognizes_quoted_windows_paths_with_spaces():
    value = 'open "E:\\Projects\\Web App\\src\\new file.ts"'
    assert parse_prompt_paths(value) == [r"E:\Projects\Web App\src\new file.ts"]


def test_marks_context_truncated_for_large_unmatched_file(tmp_path):
    root, service, _ = make_service(tmp_path)
    source = root / "large.txt"
    source.write_text("x" * 12000, encoding="utf-8")

    context = service.build_context("resume este archivo", [source], max_chars=2000)
    assert "[CONTEXT TRUNCATED:" in context


def test_sensitive_scan_supplies_local_matches_without_external_services(tmp_path):
    root, service, _ = make_service(tmp_path)
    source = root / "settings.py"
    source.write_text('email = "person@example.com"\nphone = "+1 (555) 123-4567"\n', encoding="utf-8")

    context = service.build_context("anonimiza correos y teléfonos", [source])
    assert "LOCAL SENSITIVE DATA SCAN" in context
    assert "person@example.com" in context
    assert "+1 (555) 123-4567" in context

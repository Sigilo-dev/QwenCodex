from unittest.mock import Mock

import pytest

from ChangeHistory import ChangeHistory
from ChatWindow import ProjectTaskWorker
from Documents import escape_literal_ampersands, validate_page
from EditRecovery import PatchConflict, resolve_edits
from FileOperations import FileAccessError, FileOperations


def test_html_text_ampersands_leave_code_and_entities_alone():
    page = ('<!doctype html><html><head><style>p{color:navy}</style></head>'
            '<body><p>Flor & Gelato &amp; Friends</p><script>if (a && b) run()</script></body></html>')
    assert validate_page(page, "") == page.replace("Flor & ", "Flor &amp; ")
    attr = '<a href="?a=1&b=2">X &#38; Y</a>'
    assert escape_literal_ampersands(attr) == attr


def test_aligned_block_rejects_ambiguous_indentation():
    source = "    if ready:\n        run()"
    edit = dict(old_text="if ready:\n    run()", new_text="if ready:\n    start()")
    assert resolve_edits(source, [edit]) == (source.replace("run", "start"), 1)
    with pytest.raises(PatchConflict):
        resolve_edits(source + "\n" + source, [edit])


def test_patch_cannot_cascade_and_undo_is_byte_exact(tmp_path):
    files = FileOperations()
    files.set_working_root(tmp_path)
    path = tmp_path / "sample.py"
    original = b"a()\r\nb()\r\n"
    path.write_bytes(original)
    edits = [dict(old_text=a, new_text=b, expected_count=1) for a, b in [("a()", "b()"), ("b()", "c()")]]
    plan = files.prepare_changes([dict(operation="patch", path=str(path), edits=edits)])
    history = ChangeHistory(tmp_path / "history")
    files.apply_changes(plan, history)
    assert path.read_bytes() == b"b()\r\nc()\r\n"
    files.undo(history)
    assert path.read_bytes() == original


@pytest.mark.parametrize("case", ["create", "patch", "redirect", "stale"])
def test_repair_only_previews_the_requested_file(tmp_path, case):
    path = tmp_path / "sample.py"
    files = FileOperations()
    files.set_working_root(tmp_path)
    client = Mock()
    worker = ProjectTaskWorker(client, files, "fix", [], [], "test", 8192)
    original = dict(operation="create", path=str(path), new_text="def broken(:", exclusive_create=True)
    fixed = dict(operation="create", path=str(path), new_text="def fixed():\n    return 1")
    if case in {"patch", "stale"}:
        path.write_text("value = 2")
        edit = dict(old_text="value = 3", new_text="value = 4", expected_count=1)
        original = dict(operation="patch", path=str(path), edits=[edit])
        fixed = dict(original, edits=[dict(edit, old_text="value = 2")])
    if case == "redirect":
        fixed["path"] = str(tmp_path / "other.py")
    result = dict(changes=[original], message="test")
    client.chat.return_value = dict(kind="proposal", changes=[fixed])
    with pytest.raises(PatchConflict) as caught:
        files.prepare_changes([original])
    if case == "stale":
        path.write_text("value = 2\nextra = 1")
    if case in {"redirect", "stale"}:
        with pytest.raises(FileAccessError):
            worker.repair_preview(result, [], caught.value)
        assert "_plan" not in result
    else:
        worker.repair_preview(result, [], caught.value)
        assert result["_plan"].after[path].decode() == fixed.get("new_text", "value = 4")
        if case == "create":
            assert result["changes"][0]["exclusive_create"] and not path.exists()
        assert caught.value.hint in client.chat.call_args.args[0][-1]["content"]
    assert client.chat.call_count == 1

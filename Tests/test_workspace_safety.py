from pathlib import Path

import pytest

from ChangeHistory import ChangeHistory
from FileOperations import FileAccessError, FileOperations
from Workspace import Workspace, needs_approval


def test_chat_and_memory_survive_restart_outside_project(tmp_path):
    installation = tmp_path / "install"
    project = tmp_path / "repo"
    project.mkdir()
    store = Workspace(installation / "LocalWorkspace")
    chat = store.new_chat(str(project))
    chat["messages"] = [{"role": "user", "content": "Continúa el módulo"}]
    chat["draft"] = "Siguiente paso"
    store.save_chat(chat)
    store.set_memory(str(project), "Usar nombres en español")
    reopened = Workspace(installation / "LocalWorkspace")
    assert reopened.load_chat(chat["id"])["draft"] == "Siguiente paso"
    assert reopened.memory(str(project)) == "Usar nombres en español"
    assert list(project.iterdir()) == []


def service(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    files = FileOperations()
    files.set_working_root(project)
    return project, files, ChangeHistory(tmp_path / "versions")


def test_folder_move_keeps_binary_empty_folders_and_persistent_backup(tmp_path):
    root, files, history = service(tmp_path)
    source = root / "old"
    source.mkdir()
    (source / "empty").mkdir()
    (source / "asset.bin").write_bytes(b"\x00\xff\x01")
    destination = root / "new"
    plan = files.prepare_changes([{"operation": "move_directory", "path": str(source), "destination": str(destination)}])
    files.apply_changes(plan, history)
    assert not source.exists()
    assert (destination / "asset.bin").read_bytes() == b"\x00\xff\x01"
    snapshots = list(history.backups_dir.glob("*/before-tree/asset.bin"))
    assert snapshots[0].read_bytes() == b"\x00\xff\x01"
    files.undo(ChangeHistory(history.storage_dir))
    assert (source / "empty").is_dir() and not destination.exists()


def test_changed_folder_and_root_moves_are_rejected(tmp_path):
    root, files, history = service(tmp_path)
    source = root / "old"
    source.mkdir()
    (source / "a.txt").write_text("a")
    plan = files.prepare_changes([{"operation": "move", "path": str(source), "destination": str(root / "new")}])
    (source / "a.txt").write_text("changed")
    with pytest.raises(FileAccessError, match="changed"):
        files.apply_changes(plan, history)
    with pytest.raises(FileAccessError, match="root"):
        files.prepare_changes([{"operation": "move", "path": str(root), "destination": str(root / "other")}])


def test_mkdir_undo_does_not_remove_new_user_files(tmp_path):
    root, files, history = service(tmp_path)
    folder = root / "created"
    files.apply_changes(files.prepare_changes([{"operation": "mkdir", "path": str(folder)}]), history)
    (folder / "mine.txt").write_text("user")
    with pytest.raises(FileAccessError, match="contains"):
        files.undo(history)
    assert (folder / "mine.txt").read_text() == "user"


def test_more_than_twenty_versions_and_sequential_undo(tmp_path):
    root, files, history = service(tmp_path)
    path = root / "a.txt"
    path.write_text("0")
    for value in range(25):
        files.apply_changes(files.prepare_changes([{"operation": "replace", "path": str(path),
            "old_text": str(value), "new_text": str(value + 1)}]), history)
    assert len(ChangeHistory(history.storage_dir).entries) == 25
    files.undo(history)
    files.undo(history)
    assert path.read_text() == "23"
    assert len(list(history.backups_dir.glob("*/after-*.bin"))) == 25


def test_recovery_of_partial_file_write_after_restart(tmp_path):
    root, files, history = service(tmp_path)
    a, b = root / "a.txt", root / "b.txt"
    a.write_bytes(b"old")
    b.write_bytes(b"old")
    history.stage("interrupted", {a: b"old", b: b"old"}, {a: b"new", b: b"new"})
    a.write_bytes(b"new")
    reopened = ChangeHistory(history.storage_dir)
    assert reopened.pending
    reopened.recover(files)
    assert a.read_bytes() == b.read_bytes() == b"old"
    assert not reopened.pending


def test_recovery_refuses_unrelated_changes(tmp_path):
    root, files, history = service(tmp_path)
    path = root / "a.txt"
    history.stage("interrupted", {path: b"old"}, {path: b"new"})
    path.write_bytes(b"user-change")
    with pytest.raises(RuntimeError, match="unrelated"):
        history.recover(files)
    assert path.read_bytes() == b"user-change"


def test_changes_during_backup_are_preserved(tmp_path, monkeypatch):
    root, files, history = service(tmp_path)
    path = root / "a.txt"
    path.write_text("old")
    plan = files.prepare_changes([{"operation": "replace", "path": str(path), "old_text": "old", "new_text": "new"}])
    original = history.stage
    def stage(*args):
        entry = original(*args)
        path.write_text("external")
        return entry
    monkeypatch.setattr(history, "stage", stage)
    with pytest.raises(FileAccessError, match="backed up"):
        files.apply_changes(plan, history)
    assert path.read_text() == "external"


def test_git_and_private_data_remain_protected_in_all_access_modes(tmp_path):
    root, files, _ = service(tmp_path)
    private = root / "private"
    private.mkdir()
    files.protected_roots = [private]
    for path in (root / ".git" / "config", private / "chat.json", root / ".." / "escape.txt"):
        with pytest.raises(FileAccessError):
            files.require_authorized(path)
    assert needs_approval("ask")
    assert not needs_approval("auto")
    assert needs_approval("auto", directory=True)
    assert not needs_approval("full", directory=True)
    assert all(needs_approval(mode, external=True) for mode in ("ask", "auto"))
    assert not needs_approval("full", external=True)

def test_repository_assets_named_models_survive_copy_verification_and_undo(tmp_path):
    from FileOperations import tree_fingerprint
    from RepositoryJobs import Fork
    from types import SimpleNamespace

    root, files, history = service(tmp_path)
    source = root / "three.js"
    asset = source / "examples" / "models" / "mesh.gltf"
    asset.parent.mkdir(parents=True)
    asset.write_bytes(b"original model fixture")
    (source / ".Git").mkdir()
    (source / ".Git" / "config").write_text("metadata")
    (source / "NODE_MODULES").mkdir()
    target = root / "bend-3d"
    job = Fork(source, target, "bend-3d", "Copy repository assets", "test")
    worker = SimpleNamespace(files=files, progress=SimpleNamespace(emit=lambda _: None),
                             isInterruptionRequested=lambda: False)
    outcome = job.run(worker, "Copia de trabajo", [])
    files.apply_changes(outcome["_plan"], history)
    copy = history.entries[0]["directory"]
    assert "examples/models/mesh.gltf" in copy["fingerprint"]
    assert "Copia verificada" in job.verify(copy, history.entries)["message"]
    assert list(files.iter_directories([target]))
    assert files.require_authorized(target / asset.relative_to(source)).read_bytes() == asset.read_bytes()
    assert not (target / ".Git").exists() and not (target / "NODE_MODULES").exists()
    assert tree_fingerprint(target) == tree_fingerprint(source, clean_checkout=True)
    files.undo(history)
    assert not target.exists() and asset.is_file()


def test_storage_protection_uses_installation_paths(tmp_path, monkeypatch):
    from FileOperations import tree_fingerprint
    from GitHubClone import GitHubCloneError, validate_clone_root

    install = tmp_path / "QwenCode"
    monkeypatch.setattr("FileOperations.installation_dir", lambda: install)
    (install / "models").mkdir(parents=True)
    (install / "OllamaRuntime").mkdir()
    public = tmp_path / "repo" / "models"
    public.mkdir(parents=True)
    (public / "mesh.json").write_text("{}")
    files = FileOperations()
    files.set_working_root(tmp_path)
    assert validate_clone_root(public) == public
    assert list(files.iter_files([tmp_path])) == [public / "mesh.json"]
    for target in (install / "models", install / "OllamaRuntime"):
        assert not files.is_authorized(target)
        with pytest.raises(GitHubCloneError, match="protegida"):
            validate_clone_root(target)
        with pytest.raises(FileAccessError, match="protected"):
            tree_fingerprint(target)
    with pytest.raises(FileAccessError, match="protected"):
        files._prepare_copy(install, tmp_path / "copy", "Copy", clean_checkout=True)
    with pytest.raises(FileAccessError, match="protected"):
        files._prepare_copy(public, install / "models" / "copy", "Copy", clean_checkout=True)

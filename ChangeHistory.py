from __future__ import annotations

import shutil
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

from FileOperations import sha256, tree_fingerprint
from Workspace import Workspace, installation_dir, save_json


class ChangeHistory:
    """Durable write journal and retained before/after versions. No Git commands."""

    def __init__(self, storage_dir: str | Path | None = None):
        self.storage_dir = Path(storage_dir) if storage_dir else installation_dir() / "LocalWorkspace" / "Versions"
        self.backups_dir = self.storage_dir / "backups"
        self.manifest_path = self.storage_dir / "history.json"
        self.backups_dir.mkdir(parents=True, exist_ok=True)
        self._manifest = Workspace.read_json(self.manifest_path, {"entries": []})

    def _save(self):
        save_json(self.manifest_path, self._manifest)

    def _new_entry(self, label: str) -> tuple[dict, Path]:
        if self.pending:
            raise RuntimeError("Recover the interrupted operation before continuing.")
        operation_id = uuid.uuid4().hex
        folder = self.backups_dir / operation_id
        folder.mkdir()
        return {"id": operation_id, "label": label, "created_at": datetime.now(timezone.utc).isoformat(),
                "state": "staged", "before": [], "after": []}, folder

    def stage(self, label, before, after):
        from FileOperations import FileOperations
        entry, folder = self._new_entry(label)
        for side, values in (("before", before), ("after", after)):
            for index, (path, data) in enumerate(values.items()):
                relative = None
                if data is not None:
                    backup = folder / f"{side}-{index:04d}.bin"
                    FileOperations._atomic_write(backup, data)
                    if sha256(backup.read_bytes()) != sha256(data):
                        raise RuntimeError("Backup verification failed. No changes applied.")
                    relative = str(backup.relative_to(self.storage_dir))
                entry[side].append({"path": str(path), "backup": relative,
                                    "sha256": sha256(data) if data is not None else None})
        self._manifest["entries"].append(entry)
        self._save()
        return entry

    def stage_directory(self, label, operation):
        entry, folder = self._new_entry(label)
        entry["directory"] = operation
        if operation["operation"] in {"move_directory", "archive_directory"}:
            snapshot = folder / "before-tree"
            def durable_copy(source, destination):
                with open(source, "rb") as src, open(destination, "wb") as dst:
                    shutil.copyfileobj(src, dst, 1024 * 1024)
                    dst.flush()
                    os.fsync(dst.fileno())
                shutil.copystat(source, destination)
                return destination
            shutil.copytree(operation["path"], snapshot, symlinks=True, copy_function=durable_copy)
            if tree_fingerprint(snapshot, operation.get("include_repository", False)) != operation["fingerprint"]:
                raise RuntimeError("The folder backup does not match the preview.")
        self._manifest["entries"].append(entry)
        self._save()
        return entry

    def archive_path(self, entry):
        folder = (self.backups_dir / entry["id"]).resolve(strict=True)
        if folder.parent != self.backups_dir.resolve() or folder.name != entry["id"]:
            raise RuntimeError("Invalid backup directory.")
        return folder / "retained-tree"

    def restore_archive(self, entry):
        operation = entry["directory"]
        source = Path(operation["path"])
        archive = self.archive_path(entry)
        if source.exists() or source.is_symlink():
            raise RuntimeError("The original path is occupied. Its contents were preserved.")
        if not archive.is_dir() or archive.is_symlink() or tree_fingerprint(archive, True) != operation["fingerprint"]:
            raise RuntimeError("The archived folder changed. No paths were replaced.")
        os.rename(archive, source)

    def commit(self, entry):
        entry["state"] = "applied"
        try:
            self._save()
        except Exception:
            entry["state"] = "staged"
            raise

    def abort(self, entry):
        entry["state"] = "rolled_back"
        self._save()

    @property
    def entries(self):
        return list(reversed(self._manifest["entries"]))

    @property
    def pending(self):
        return [entry for entry in self._manifest["entries"] if entry["state"] in {"staged", "undoing"}]

    def _last(self):
        return next((entry for entry in self.entries if entry["state"] == "applied"), None)

    @property
    def can_undo(self):
        return self._last() is not None and not self.pending

    @property
    def last_label(self):
        return self._last().get("label") if self._last() else None

    @property
    def last_paths(self):
        entry = self._last()
        if not entry:
            return []
        if "directory" in entry:
            operation = entry["directory"]
            return list(dict.fromkeys([operation["path"], operation.get("destination", operation["path"])]))
        return list(dict.fromkeys(item["path"] for member in self._group_entries(entry) for item in member["after"]))

    def _group_entries(self, entry):
        identity = entry.get("operation_id")
        if not identity:
            return [entry]
        result = []
        for member in self.entries:
            if member["state"] != "applied":
                continue
            if member.get("operation_id") != identity or "directory" in member:
                break
            result.append(member)
        return list(reversed(result))

    def _undo_group(self, entries, restore_callback):
        initial, latest = {}, {}
        for member in entries:
            for item in member["before"]:
                initial.setdefault(item["path"], item)
            for item in member["after"]:
                latest[item["path"]] = item["sha256"]
        for raw, expected in latest.items():
            path = Path(raw)
            if path.is_dir() or (sha256(path.read_bytes()) if path.is_file() else None) != expected:
                raise RuntimeError(f"A file in the logical operation changed: {path}")
        coordinator = entries[-1]
        coordinator.update(state="undoing", undo_group=[member["id"] for member in entries],
                           group_before=list(initial.values()), group_after=latest)
        self._save()
        restore_callback({Path(raw): self._backup_bytes(item) for raw, item in initial.items()}, {Path(raw): None for raw in latest})
        for member in entries:
            member["state"] = "undone"
        self._save()
        return coordinator["label"]

    def _backup_bytes(self, item):
        backup = item.get("backup")
        if not backup:
            return None
        path = (self.storage_dir / backup).resolve()
        if not path.is_relative_to(self.backups_dir.resolve()):
            raise RuntimeError("Invalid backup path.")
        data = path.read_bytes()
        if sha256(data) != item["sha256"]:
            raise RuntimeError("The backup is damaged; the current file was preserved.")
        return data

    def undo(self, restore_callback, directory_callback=None):
        if not self.can_undo:
            raise RuntimeError("There are no changes to undo or recovery is pending.")
        entry = self._last()
        group = self._group_entries(entry)
        if len(group) > 1:
            return self._undo_group(group, restore_callback)
        if "directory" in entry:
            if directory_callback is None:
                raise RuntimeError("Folder validation is missing.")
            entry["state"] = "undoing"
            self._save()
            try:
                if entry["directory"]["operation"] == "archive_directory":
                    self.restore_archive(entry)
                else:
                    directory_callback(entry["directory"])
            except Exception:
                entry["state"] = "applied"
                self._save()
                raise
        else:
            for item in entry["after"]:
                path, expected = Path(item["path"]), item["sha256"]
                if (expected is None and path.exists()) or (expected is not None and (
                        not path.is_file() or sha256(path.read_bytes()) != expected)):
                    raise RuntimeError(f"The file changed after the operation: {path}")
            before = {Path(item["path"]): self._backup_bytes(item) for item in entry["before"]}
            entry["state"] = "undoing"
            self._save()
            restore_callback(before, {Path(item["path"]): None for item in entry["after"]})
        entry["state"] = "undone"
        self._save()
        return entry["label"]

    def recover(self, files):
        """Recover only known before/after states, never overwrite unrelated changes."""
        for entry in self.pending:
            if entry.get("undo_group"):
                for item in entry["group_before"]:
                    path = files.require_authorized(item["path"])
                    actual = sha256(path.read_bytes()) if path.is_file() else None
                    if path.is_dir() or actual not in {item["sha256"], entry["group_after"][item["path"]]}:
                        raise RuntimeError(f"An unrelated edit blocks logical recovery: {path}")
                files._restore({files.require_authorized(item["path"]): self._backup_bytes(item) for item in entry["group_before"]}, {})
                for member in self._manifest["entries"]:
                    if member["id"] in entry["undo_group"]:
                        member["state"] = "undone"
                self._save()
                continue
            if "directory" in entry:
                operation = entry["directory"]
                source = files.require_authorized(operation["path"])
                if operation["operation"] == "archive_directory":
                    if not source.exists():
                        self.restore_archive(entry)
                    elif self.archive_path(entry).exists() or tree_fingerprint(source, True) != operation["fingerprint"]:
                        raise RuntimeError("Archive recovery would overwrite a modified folder.")
                elif operation["operation"] == "mkdir":
                    if source.exists():
                        files.undo_directory(operation)
                else:
                    destination = files.require_authorized(operation["destination"])
                    if operation["operation"] == "copy_directory":
                        if destination.exists():
                            files.undo_directory(operation)
                    elif destination.exists() and not source.exists():
                        files.undo_directory(operation)
                    elif not source.is_dir() or destination.exists() or tree_fingerprint(source, operation.get("include_repository", False)) != operation["fingerprint"]:
                        raise RuntimeError("The folder changed during interruption; review the backup manually.")
            else:
                after = {item["path"]: item["sha256"] for item in entry["after"]}
                for item in entry["before"]:
                    path = files.require_authorized(item["path"])
                    actual = sha256(path.read_bytes()) if path.is_file() else None
                    if actual not in {item["sha256"], after.get(str(path))} or path.is_dir():
                        raise RuntimeError(f"An unrelated change will not be overwritten: {path}")
                files._restore({Path(item["path"]): self._backup_bytes(item) for item in entry["before"]}, {})
            entry["state"] = "recovered"
            self._save()

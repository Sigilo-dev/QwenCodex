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
            raise RuntimeError("Recupera la operación interrumpida antes de continuar.")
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
                    relative = str(backup.relative_to(self.storage_dir))
                entry[side].append({"path": str(path), "backup": relative,
                                    "sha256": sha256(data) if data is not None else None})
        self._manifest["entries"].append(entry)
        self._save()
        return entry

    def stage_directory(self, label, operation):
        entry, folder = self._new_entry(label)
        entry["directory"] = operation
        if operation["operation"] != "mkdir":
            snapshot = folder / "before-tree"
            def durable_copy(source, destination):
                with open(source, "rb") as src, open(destination, "wb") as dst:
                    shutil.copyfileobj(src, dst, 1024 * 1024)
                    dst.flush()
                    os.fsync(dst.fileno())
                shutil.copystat(source, destination)
                return destination
            shutil.copytree(operation["path"], snapshot, symlinks=True, copy_function=durable_copy)
            if tree_fingerprint(snapshot) != operation["fingerprint"]:
                raise RuntimeError("El respaldo de carpeta no coincide con la vista previa.")
        self._manifest["entries"].append(entry)
        self._save()
        return entry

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
        return list(dict.fromkeys(item["path"] for item in entry["after"]))

    def _backup_bytes(self, item):
        backup = item.get("backup")
        if not backup:
            return None
        path = (self.storage_dir / backup).resolve()
        if not path.is_relative_to(self.backups_dir.resolve()):
            raise RuntimeError("Ruta de respaldo inválida.")
        data = path.read_bytes()
        if sha256(data) != item["sha256"]:
            raise RuntimeError("El respaldo está dañado; se conserva el archivo actual.")
        return data

    def undo(self, restore_callback, directory_callback=None):
        if not self.can_undo:
            raise RuntimeError("No hay cambios para deshacer o hay una recuperación pendiente.")
        entry = self._last()
        if "directory" in entry:
            if directory_callback is None:
                raise RuntimeError("Falta la validación de carpetas.")
            entry["state"] = "undoing"
            self._save()
            try:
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
                    raise RuntimeError(f"El archivo cambió después de la operación: {path}")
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
            if "directory" in entry:
                operation = entry["directory"]
                source = files.require_authorized(operation["path"])
                if operation["operation"] == "mkdir":
                    if source.exists():
                        files.undo_directory(operation)
                else:
                    destination = files.require_authorized(operation["destination"])
                    if destination.exists() and not source.exists():
                        files.undo_directory(operation)
                    elif not source.is_dir() or destination.exists() or tree_fingerprint(source) != operation["fingerprint"]:
                        raise RuntimeError("La carpeta cambió durante la interrupción; revisa el respaldo manualmente.")
            else:
                after = {item["path"]: item["sha256"] for item in entry["after"]}
                for item in entry["before"]:
                    path = files.require_authorized(item["path"])
                    actual = sha256(path.read_bytes()) if path.is_file() else None
                    if actual not in {item["sha256"], after.get(str(path))} or path.is_dir():
                        raise RuntimeError(f"No se sobrescribe un cambio ajeno: {path}")
                files._restore({Path(item["path"]): self._backup_bytes(item) for item in entry["before"]}, {})
            entry["state"] = "recovered"
            self._save()

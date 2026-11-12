from __future__ import annotations

import json
import os
import shutil
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

from FileOperations import sha256


class ChangeHistory:
    """Small persistent stack of local file backups used to undo an applied change."""

    def __init__(self, storage_dir: str | Path | None = None):
        if storage_dir is None:
            storage_dir = Path(__file__).resolve().parent / "data"
        self.storage_dir = Path(storage_dir)
        self.backups_dir = self.storage_dir / "backups"
        self.manifest_path = self.storage_dir / "history.json"
        self.backups_dir.mkdir(parents=True, exist_ok=True)
        self._manifest = self._load()

    def _load(self) -> dict:
        try:
            data = json.loads(self.manifest_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("entries"), list):
                return data
        except (OSError, ValueError):
            pass
        return {"entries": []}

    def _save(self) -> None:
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        temp = self.manifest_path.with_suffix(".tmp")
        payload = json.dumps(self._manifest, ensure_ascii=False, indent=2)
        with temp.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, self.manifest_path)

    def stage(self, label: str, before: dict[Path, bytes | None],
              after: dict[Path, bytes | None]) -> dict:
        operation_id = uuid.uuid4().hex
        folder = self.backups_dir / operation_id
        folder.mkdir(parents=True, exist_ok=False)
        before_records = []
        try:
            for index, (path, data) in enumerate(before.items()):
                backup_rel = None
                if data is not None:
                    backup_name = f"{index:04d}.bin"
                    backup_path = folder / backup_name
                    with backup_path.open("wb") as handle:
                        handle.write(data)
                        handle.flush()
                        os.fsync(handle.fileno())
                    backup_rel = str(Path("backups") / operation_id / backup_name)
                before_records.append({
                    "path": str(path),
                    "backup": backup_rel,
                    "sha256": sha256(data) if data is not None else None,
                })
            after_records = [
                {"path": str(path), "sha256": sha256(data) if data is not None else None}
                for path, data in after.items()
            ]
        except Exception:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        return {
            "id": operation_id,
            "label": label,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "state": "staged",
            "before": before_records,
            "after": after_records,
        }

    def commit(self, entry: dict) -> None:
        entry["state"] = "applied"
        self._manifest.setdefault("entries", []).append(entry)
        self._manifest["entries"] = self._manifest["entries"][-20:]
        try:
            self._save()
        except Exception:
            self._manifest["entries"].remove(entry)
            raise

    @property
    def can_undo(self) -> bool:
        entries = self._manifest.get("entries", [])
        return bool(entries and entries[-1].get("state") == "applied")

    @property
    def last_label(self) -> str | None:
        if not self.can_undo:
            return None
        return self._manifest["entries"][-1].get("label", "Cambios")

    @property
    def last_paths(self) -> list[str]:
        if not self.can_undo:
            return []
        return list(dict.fromkeys(
            item["path"] for item in self._manifest["entries"][-1].get("after", [])
            if isinstance(item, dict) and isinstance(item.get("path"), str)
        ))

    def undo(self, restore_callback) -> str:
        if not self.can_undo:
            raise RuntimeError("No hay cambios para deshacer.")
        entry = self._manifest["entries"][-1]
        for item in entry["after"]:
            path = Path(item["path"])
            expected = item.get("sha256")
            if expected is None:
                if path.exists():
                    raise RuntimeError(f"No se deshizo: el destino cambió después de la operación: {path}")
            elif not path.is_file() or sha256(path.read_bytes()) != expected:
                raise RuntimeError(f"No se deshizo: el archivo cambió después de la operación: {path}")

        before: dict[Path, bytes | None] = {}
        for item in entry["before"]:
            path = Path(item["path"])
            backup = item.get("backup")
            before[path] = (self.storage_dir / backup).read_bytes() if backup else None
        after = {Path(item["path"]): None for item in entry["after"]}
        restore_callback(before, after)
        entry["state"] = "undone"
        self._save()
        return entry.get("label", "Cambios")

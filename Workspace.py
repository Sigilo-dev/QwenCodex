from __future__ import annotations

import json
import os
import shutil
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path


MODEL = "qwen3.5:9b"


def installation_dir() -> Path:
    return Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent


def save_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


class Workspace:
    """Private application data. Never located inside the selected project."""

    def __init__(self, root: Path | None = None):
        self.root = root or installation_dir() / "LocalWorkspace"
        self.projects_dir = self.root / "Projects"
        self.chats_dir = self.root / "Chats"
        self.versions_dir = self.root / "Versions"
        for directory in (self.root, self.projects_dir, self.chats_dir, self.versions_dir):
            directory.mkdir(parents=True, exist_ok=True)
        legacy = installation_dir() / "data"
        if root is None and (legacy / "history.json").exists() and not (self.versions_dir / "history.json").exists():
            shutil.copytree(legacy, self.versions_dir, dirs_exist_ok=True)
        self.state_path = self.root / "workspace.json"
        self.state = self.read_json(self.state_path, {"projects": [], "settings": {}})

    @staticmethod
    def read_json(path: Path, default: dict) -> dict:
        if not path.exists():
            return default
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(value, dict):
                return value
        except (ValueError, OSError) as exc:
            raise RuntimeError(f"Could not read {path}. The file was preserved for recovery: {exc}") from exc
        raise RuntimeError(f"Invalid local data: {path}")

    def save(self):
        save_json(self.state_path, self.state)

    def add_project(self, path: Path) -> None:
        value = str(path.resolve())
        if value not in self.state.setdefault("projects", []):
            self.state["projects"].append(value)
        self.state["last_project"] = value
        self.save()

    def new_chat(self, project: str = "") -> dict:
        return {"id": uuid.uuid4().hex, "title": "New Chat", "project": project,
                "messages": [], "draft": "", "updated_at": "", "memory": "", "use_memory": False}

    def save_chat(self, chat: dict):
        chat_id = chat.get("id", "")
        if not isinstance(chat_id, str) or len(chat_id) != 32 or any(c not in "0123456789abcdef" for c in chat_id):
            raise ValueError("Invalid chat identifier.")
        chat["updated_at"] = datetime.now(timezone.utc).isoformat()
        save_json(self.chats_dir / f"{chat['id']}.json", chat)
        self.state["last_chat"] = chat["id"]
        self.save()

    def load_chat(self, chat_id: str) -> dict:
        if not chat_id or len(chat_id) != 32 or any(c not in "0123456789abcdef" for c in chat_id):
            raise ValueError("Invalid chat identifier.")
        chat = self.read_json(self.chats_dir / f"{chat_id}.json", {})
        if chat and (chat.get("id") != chat_id or not isinstance(chat.get("messages"), list)
                     or any(not isinstance(item, dict) or item.get("role") not in {"user", "assistant"}
                            or not isinstance(item.get("content"), str) for item in chat["messages"])):
            raise ValueError("The chat file has an invalid format.")
        return chat

    def delete_chat(self, chat_id: str) -> None:
        """Delete one chat and its task ledger without following links."""
        if not isinstance(chat_id, str) or len(chat_id) != 32 or any(c not in "0123456789abcdef" for c in chat_id):
            raise ValueError("Invalid chat identifier.")
        root = self.chats_dir.resolve()
        chat_file = self.chats_dir / f"{chat_id}.json"
        task_dir = self.chats_dir / chat_id
        for path in (chat_file, task_dir):
            if path.is_symlink():
                raise ValueError("Refusing to delete a chat path that is a symbolic link.")
            if path.exists() and path.resolve().parent != root:
                raise ValueError("Chat path escaped the local chat folder.")
        if chat_file.exists():
            chat_file.unlink()
        if task_dir.is_dir():
            shutil.rmtree(task_dir)

    def chats(self) -> list[dict]:
        result = []
        for path in self.chats_dir.glob("*.json"):
            try:
                chat = self.read_json(path, {})
                result.append({key: chat.get(key, "") for key in ("id", "title", "project", "updated_at")})
            except RuntimeError:
                continue  # A damaged chat remains on disk; other chats remain available.
        return sorted(result, key=lambda chat: chat["updated_at"], reverse=True)

    def memory(self, project: str) -> str:
        return str(self.state.get("memory", {}).get(project, ""))

    def set_memory(self, project: str, text: str):
        self.state.setdefault("memory", {})[project] = text[:1500]
        self.save()


def needs_approval(mode: str, *, external: bool = False, directory: bool = False, clone: bool = False) -> bool:
    # The model cannot set mode or authorize roots. These are UI decisions.
    return mode not in {"auto", "full"} or external or (mode == "auto" and (directory or clone))

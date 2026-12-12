"""Bounded, per-request inspection. No model-generated shell commands."""
import hashlib
import os
from pathlib import Path

from FileOperations import FileAccessError


class InspectionGuard:
    def __init__(self):
        self.actions = set()
        self.evidence = set()
        self.last = ""

    def fresh(self, requests, root):
        if not isinstance(requests, list) or not 1 <= len(requests) <= 6:
            raise FileAccessError("Expected one to six inspection requests.")
        fresh = []
        for item in requests:
            action = item["action"]
            if action == "search":
                key = (action, item.get("query", "").strip().casefold())
            else:
                raw = Path(item.get("path", ""))
                path = raw if raw.is_absolute() else Path(root) / raw
                key = (action, os.path.normcase(os.path.normpath(path)),
                       item.get("symbol") if action == "read_symbol" else None,
                       item.get("line", 1) if action.startswith("read_") else None)
            if key not in self.actions:
                fresh.append(item)
                self.actions.add(key)
        return fresh

    def observe(self, evidence):
        self.last = evidence
        digest = hashlib.sha256(evidence.strip().encode()).digest()
        if digest in self.evidence:
            return True
        self.evidence.add(digest)
        return False


def describe_path(files, roots, raw, listing=False):
    if not raw:
        raise FileAccessError("Missing inspection path.")
    path = files.require_task_scope(raw, files.task_scopes or roots)
    result = {"path": str(path)}
    try:
        info = path.stat()
    except FileNotFoundError:
        return dict(result, status="missing", hint="Check the parent. Do not retry this path.")
    if not path.is_dir():
        return dict(result, status="file", bytes=info.st_size)
    result["status"] = "directory"
    if listing:
        entries = []
        for index, child in enumerate(path.iterdir()):
            if index >= 100:
                result["truncated"] = True
                break
            if files.is_authorized(child):
                entries.append(child.name + ("/" if child.is_dir() else ""))
        result["entries"] = sorted(entries)
    return result

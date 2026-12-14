"""Bounded, per-request inspection. No model-generated shell commands."""
import hashlib
import os
from pathlib import Path

from FileOperations import FileAccessError


# Inspection capabilities exposed to the model. Execution still checks each path.
INSPECTION_TOOLS = {
    "search": ("query",),
    "stat": ("path",),
    "list_directory": ("path",),
    "read_section": ("path",),
    "read_symbol": ("path", "symbol"),
}


def inspection_schema(schema, *, single_file=False):
    properties = schema["properties"]["requests"]["items"]["properties"]
    names = ("stat", "read_section", "read_symbol") if single_file else tuple(INSPECTION_TOOLS)
    variants = []
    for name in names:
        required = INSPECTION_TOOLS[name]
        fields = {field: properties[field] for field in required}
        if name in {"read_section", "read_symbol"}:
            fields["line"] = properties["line"]
        fields["action"] = {"type": "string", "enum": [name]}
        variants.append({"type": "object", "properties": fields, "additionalProperties": False,
                         "required": ["action", *required]})
    schema["properties"]["requests"]["items"] = {"anyOf": variants}
    return names


class InspectionGuard:
    def __init__(self, allowed=None):
        self.allowed = frozenset(INSPECTION_TOOLS if allowed is None else allowed)
        self.actions = set()
        self.evidence = set()
        self.last = ""

    def fresh(self, requests, root):
        if not isinstance(requests, list) or not 1 <= len(requests) <= 6:
            raise FileAccessError("Expected one to six inspection requests.")
        fresh = []
        for item in requests:
            action = item.get("action") if isinstance(item, dict) else None
            if not isinstance(action, str) or action not in self.allowed:
                raise FileAccessError("Inspection action is unavailable for this task.")
            if any(not isinstance(item.get(field), str) or not item[field].strip()
                   for field in INSPECTION_TOOLS[action]):
                raise FileAccessError(f"Missing input for inspection action {action}.")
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


class TaskSupervisor:
    """Check outcomes using the request and tool results, before preparing writes."""

    def __init__(self, *, edit_expected=False, tools=None):
        self.edit_expected = edit_expected
        self.inspection = InspectionGuard(tools)
        self._observations = []

    def observe(self, evidence):
        repeated = self.inspection.observe(evidence)
        if evidence.strip() and not repeated:
            self._observations.append(evidence)
        return repeated

    def context(self, budget):
        """Share evidence across rounds with space reserved for the latest read."""
        remaining = max(0, budget)
        sections = []
        for index, evidence in enumerate(reversed(self._observations)):
            if not remaining:
                break
            limit = remaining if index or len(self._observations) == 1 else max(1, remaining * 2 // 3)
            part = evidence[:limit]
            remaining -= len(part) + 2
            sections.append(part)
        return "\n\n".join(reversed(sections))

    def missing_outcome(self, result):
        if result["kind"] == "reply":
            if result["changes"]:
                return "A reply cannot contain pending operations. Return a proposal or explain the blocker."
            if self.edit_expected:
                return "The user requested file edits. Return exact scoped edits or identify the concrete blocker."
            if not result["message"].strip():
                return "Return a non-empty answer grounded in the evidence."
        if (self.edit_expected and result["kind"] == "proposal"
                and all(change.get("operation") == "mkdir" for change in result["changes"])):
            return "Creating directories alone does not edit file contents. Return the requested file edits."
        return None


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

"""Optional, explicitly approved local LSP rename over an isolated source snapshot."""
from __future__ import annotations

import json
import queue
import shutil
import subprocess
import tempfile
import threading
import time
import os
from pathlib import Path
from urllib.parse import unquote, urlsplit

from FileOperations import FileAccessError, decode_text, normalize_newlines, sha256


def available_server(suffix):
    name = "pylsp" if suffix == ".py" else "clangd" if suffix in {".cpp", ".c", ".h"} else None
    executable = shutil.which(name) if name else None
    if executable and os.name == "nt" and Path(executable).suffix.casefold() != ".exe":
        return None
    return executable


def position_offset(text, position):
    lines = text.splitlines(keepends=True)
    row, column = position.get("line"), position.get("character")
    if type(row) is not int or type(column) is not int or row < 0 or column < 0:
        raise FileAccessError("Invalid LSP range.")
    if row == len(lines) and column == 0:
        return len(text)
    if row >= len(lines):
        raise FileAccessError("LSP range is outside the document.")
    line = lines[row].rstrip("\r\n")
    units = 0
    for offset, char in enumerate(line):
        if units == column:
            return sum(map(len, lines[:row])) + offset
        units += len(char.encode("utf-16-le")) // 2
    if units == column:
        return sum(map(len, lines[:row])) + len(line)
    raise FileAccessError("LSP range splits a character or exceeds a line.")


def workspace_patches(files, edit, snapshots):
    def uri_key(uri):
        parts = urlsplit(uri)
        if parts.scheme != "file" or parts.netloc not in {"", "localhost"}:
            raise FileAccessError("Only local snapshot file URIs are accepted.")
        return os.path.normcase(unquote(parts.path))
    mapped = {uri_key(uri): value for uri, value in snapshots.items()}
    changes = dict(edit.get("changes", {}))
    for document in edit.get("documentChanges", []):
        if "textDocument" not in document or document.get("kind"):
            raise FileAccessError("LSP file creation/moves are unsupported; propose explicit file operations.")
        uri = document["textDocument"]["uri"]
        if uri in changes:
            raise FileAccessError("Duplicate LSP document edits.")
        changes[uri] = document["edits"]
    output = []
    for uri, edits in changes.items():
        key = uri_key(uri)
        if key not in mapped:
            raise FileAccessError("The server proposed an edit outside the authorized snapshot.")
        path, raw = mapped[key]
        if files.read_bytes(path) != raw:
            raise FileAccessError(f"File changed during semantic analysis: {path}")
        text = normalize_newlines(decode_text(raw).text)
        ranges = []
        for item in edits:
            if item.get("annotationId") or not isinstance(item.get("newText"), str):
                raise FileAccessError("Unsupported annotated LSP edit.")
            start = position_offset(text, item["range"]["start"])
            end = position_offset(text, item["range"]["end"])
            if start > end:
                raise FileAccessError("Invalid LSP edit order.")
            ranges.append((start, end, item["newText"]))
        ranges.sort()
        if any(a[1] > b[0] or a[0] == b[0] for a, b in zip(ranges, ranges[1:])):
            raise FileAccessError("Overlapping LSP edits.")
        new = text
        for start, end, replacement in reversed(ranges):
            new = new[:start] + replacement + new[end:]
        if new != text:
            output.append({"operation": "replace", "path": str(path), "old_text": text, "new_text": new, "expected_count": 1, "_lsp_edit_count": len(ranges)})
    if not output:
        raise FileAccessError("The language server returned no edits.")
    return output


class LspSession:
    def __init__(self, executable, root):
        args = [executable] + (["--background-index=false", "--enable-config=false"] if Path(executable).stem == "clangd" else [])
        self.process = subprocess.Popen(args, cwd=root, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                        shell=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.messages = queue.Queue()
        self.sequence = 0
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        try:
            while True:
                headers = {}
                while True:
                    line = self.process.stdout.readline()
                    if not line:
                        raise EOFError("LSP closed its output")
                    if line in (b"\r\n", b"\n"):
                        break
                    key, value = line.decode("ascii").split(":", 1)
                    headers[key.lower()] = value.strip()
                size = int(headers["content-length"])
                if size > 8_000_000:
                    raise ValueError("LSP message too large")
                raw = self.process.stdout.read(size)
                self.messages.put(json.loads(raw))
        except Exception as exc:
            self.messages.put(exc)

    def send(self, message):
        raw = json.dumps({"jsonrpc": "2.0", **message}).encode("utf-8")
        self.process.stdin.write(f"Content-Length: {len(raw)}\r\n\r\n".encode("ascii") + raw)
        self.process.stdin.flush()

    def request(self, method, params, cancelled=lambda: False):
        self.sequence += 1
        identity = self.sequence
        self.send({"id": identity, "method": method, "params": params})
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            if cancelled():
                raise FileAccessError("Semantic analysis cancelled.")
            try:
                message = self.messages.get(timeout=0.15)
            except queue.Empty:
                continue
            if isinstance(message, Exception):
                raise FileAccessError(f"Language server disconnected: {message}")
            if "method" in message and "id" in message:
                self.send({"id": message["id"], "error": {"code": -32601, "message": "Client-side actions are disabled"}})
            elif message.get("id") == identity:
                if message.get("error"):
                    raise FileAccessError("The language server could not complete this rename.")
                return message.get("result")
        raise FileAccessError("Language server timed out.")

    def close(self):
        self.process.kill()
        self.process.communicate(timeout=5)


def semantic_rename(files, item):
    path = files._model_path(item.get("path", ""))
    executable = available_server(path.suffix.lower())
    if not executable:
        raise FileAccessError("Semantic rename is unavailable: no compatible local language server. Choose an explicit literal or syntax edit; no global replacement was performed.")
    if not getattr(files, "lsp_approved", False):
        raise FileAccessError("Starting a language server requires explicit task approval in the existing permission flow.")
    if any(files._is_within(Path(executable).resolve(), root) for root in files.authorized_roots):
        raise FileAccessError("A repository-local language server cannot be executed.")
    if not re_identifier(item.get("new_name")):
        raise FileAccessError("Invalid semantic replacement name.")
    if type(item.get("line")) is not int or item["line"] < 1 or type(item.get("character")) is not int or item["character"] < 0:
        raise FileAccessError("Semantic rename requires a declaration line and UTF-16 column.")
    from RepositoryIntelligence import analyze
    root = files.require_authorized(files.working_root)
    snapshots = {}
    with tempfile.TemporaryDirectory(prefix="QwenCodex-LSP-") as temporary:
        target = Path(temporary)
        total = 0
        for source in files.iter_files(files.task_scopes or [root]):
            if files.cancelled():
                raise FileAccessError("Semantic snapshot cancelled.")
            suffixes = {".py"} if path.suffix.lower() == ".py" else {".c", ".cpp", ".h"}
            if source.suffix.lower() not in suffixes:
                continue
            raw = files.read_bytes(source)
            if any(symbol["name"] == item["new_name"] for symbol in analyze(source, decode_text(raw).text)["symbols"]):
                raise FileAccessError("The replacement name already has a declaration; resolve the potential collision first.")
            total += len(raw)
            if total > 32_000_000 or len(snapshots) >= 3000:
                raise FileAccessError("Semantic snapshot exceeds the bounded server workspace.")
            copy = target / source.relative_to(root)
            copy.parent.mkdir(parents=True, exist_ok=True)
            copy.write_text(normalize_newlines(decode_text(raw).text), encoding="utf-8")
            snapshots[copy.as_uri()] = (source, raw)
        uri = (target / path.relative_to(root)).as_uri()
        if uri not in snapshots:
            raise FileAccessError("Semantic source is outside the snapshot.")
        client = LspSession(executable, temporary)
        try:
            init = client.request("initialize", {"processId": None, "rootUri": target.as_uri(), "capabilities": {"general": {"positionEncodings": ["utf-16"]}}}, files.cancelled)
            capabilities = (init or {}).get("capabilities", {})
            if not capabilities.get("renameProvider") or capabilities.get("positionEncoding", "utf-16") != "utf-16":
                raise FileAccessError("The installed server does not support compatible semantic renames.")
            client.send({"method": "initialized", "params": {}})
            text = normalize_newlines(decode_text(snapshots[uri][1]).text)
            client.send({"method": "textDocument/didOpen", "params": {"textDocument": {"uri": uri, "languageId": "python" if path.suffix == ".py" else "cpp", "version": 1, "text": text}}})
            position = {"line": item.get("line", 0) - 1, "character": item.get("character", 0)}
            position_offset(text, position)
            edit = client.request("textDocument/rename", {"textDocument": {"uri": uri}, "position": position, "newName": item["new_name"]}, getattr(files, "cancelled", lambda: False))
            return workspace_patches(files, edit or {}, snapshots)
        finally:
            client.close()


def re_identifier(value):
    import re
    return isinstance(value, str) and bool(re.fullmatch(r"[A-Za-z_][\w]*", value))

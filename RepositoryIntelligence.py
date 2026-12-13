"""Offline syntax index and bounded retrieval. Every source access goes through FileOperations."""
from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import heapq
from collections import Counter
from itertools import islice
from contextlib import contextmanager
from pathlib import Path

from tree_sitter import Language, Parser
import tree_sitter_python
import tree_sitter_javascript
import tree_sitter_typescript
import tree_sitter_json
import tree_sitter_html
import tree_sitter_css
import tree_sitter_c
import tree_sitter_cpp

from FileOperations import FileAccessError, decode_text, normalize_newlines, sha256

GRAMMARS = {
    ".py": ("python", tree_sitter_python.language),
    ".js": ("javascript", tree_sitter_javascript.language),
    ".jsx": ("javascript", tree_sitter_javascript.language),
    ".mjs": ("javascript", tree_sitter_javascript.language),
    ".cjs": ("javascript", tree_sitter_javascript.language),
    ".ts": ("typescript", tree_sitter_typescript.language_typescript),
    ".tsx": ("tsx", tree_sitter_typescript.language_tsx),
    ".json": ("json", tree_sitter_json.language),
    ".html": ("html", tree_sitter_html.language),
    ".css": ("css", tree_sitter_css.language),
    ".c": ("c", tree_sitter_c.language), ".h": ("cpp", tree_sitter_cpp.language),
    ".cpp": ("cpp", tree_sitter_cpp.language),
}
DEFINITIONS = {"function_definition", "function_declaration", "method_definition", "method_declaration",
               "class_definition", "class_declaration", "interface_declaration", "type_alias_declaration",
               "arrow_function", "function_expression", "generator_function_declaration"}
IDENTIFIERS = {"identifier", "type_identifier", "property_identifier", "field_identifier"}
MAX_PARSE_BYTES = 2_000_000


def parse_code(path: Path, text: str):
    grammar = GRAMMARS.get(path.suffix.lower())
    if not grammar:
        return None
    return Parser(Language(grammar[1]())).parse(text.encode("utf-8"))


def walk(node):
    stack = [node]
    while stack:
        current = stack.pop()
        yield current
        stack.extend(reversed(current.named_children))


def analyze(path: Path, text: str) -> dict:
    data = text.encode("utf-8")
    tree = parse_code(path, text) if len(data) <= MAX_PARSE_BYTES else None
    result = {"language": GRAMMARS.get(path.suffix.lower(), (path.suffix.lstrip(".") or "text",))[0],
              "parser": "tree-sitter" if tree else "text", "syntax_errors": bool(tree and tree.root_node.has_error),
              "symbols": [], "references": [], "imports": [], "exports": [], "urls": [], "paths": [], "dependencies": [], "calls": []}
    if tree:
        declaration_spans = set()
        for node in walk(tree.root_node):
            if node.type in DEFINITIONS:
                name = node.child_by_field_name("name")
                if name is None and node.parent and node.parent.type in {"variable_declarator", "assignment"}:
                    name = node.parent.child_by_field_name("name") or node.parent.child_by_field_name("left")
                if name is None and node.type == "function_definition":
                    declarator = node.child_by_field_name("declarator")
                    if declarator:
                        name = next((n for n in walk(declarator) if n.type in IDENTIFIERS), None)
                if name:
                    body = node.child_by_field_name("body")
                    scope = []
                    ancestor = node.parent
                    while ancestor:
                        if ancestor.type in DEFINITIONS:
                            owner = ancestor.child_by_field_name("name")
                            if owner:
                                scope.insert(0, owner.text.decode("utf-8"))
                        ancestor = ancestor.parent
                    declaration_spans.add((name.start_byte, name.end_byte))
                    result["symbols"].append({"name": name.text.decode("utf-8"), "kind": node.type,
                        "line": node.start_point.row + 1, "end_line": node.end_point.row + 1, "scope": scope,
                        "start": node.start_byte, "end": node.end_byte,
                        "signature": data[node.start_byte:body.start_byte if body else min(node.end_byte, node.start_byte + 300)].decode("utf-8")[:300].strip()})
            if node.type in {"import_statement", "import_from_statement", "preproc_include"}:
                result["imports"].append({"line": node.start_point.row + 1, "text": node.text.decode("utf-8")[:500]})
            if node.type in {"export_statement", "export_clause"}:
                result["exports"].append({"line": node.start_point.row + 1, "text": node.text.decode("utf-8")[:300]})
        for node in walk(tree.root_node):
            if node.type in {"call", "call_expression"} and len(result["calls"]) < 5000:
                callee = node.child_by_field_name("function")
                if callee:
                    scope = []
                    owner = node.parent
                    while owner:
                        if owner.type in DEFINITIONS:
                            name = owner.child_by_field_name("name")
                            if name:
                                scope.insert(0, name.text.decode("utf-8"))
                        owner = owner.parent
                    result["calls"].append({"source_scope": scope, "target_text": callee.text.decode("utf-8")[:200], "line": node.start_point.row + 1, "relation": "syntactic call; binding unresolved"})
            if node.type in IDENTIFIERS and len(result["references"]) < 30000:
                result["references"].append({"name": node.text.decode("utf-8"), "line": node.start_point.row + 1,
                    "column": node.start_point.column, "node": node.type,
                    "declaration": (node.start_byte, node.end_byte) in declaration_spans,
                    "relation": "lexical candidate"})
    for match in re.finditer(r"https?://[^\s<>\"')]+", text):
        if len(result["urls"]) >= 200:
            break
        result["urls"].append({"text": match.group()[:500], "line": text.count("\n", 0, match.start()) + 1})
    for item in result["imports"]:
        result["dependencies"].extend(re.findall(r"[\"']([^\"']+)[\"']", item["text"])[:8])
        match = re.match(r"(?:from|import)\s+([\w.]+)", item["text"])
        if match:
            result["dependencies"].append(match.group(1))
    for match in re.finditer(r"(?:[A-Za-z]:[\\/]|\.{1,2}/)[^\s\"'<>]+", text):
        if len(result["paths"]) >= 100:
            break
        result["paths"].append({"text": match.group()[:300], "line": text.count("\n", 0, match.start()) + 1})
    return result


def cache_directory() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home() / ".cache"))) / "QwenCodex" / "Indexes"


class RepositoryIndex:
    def __init__(self, files, roots, storage: Path | None = None):
        self.files = files
        self.roots = tuple(sorted({files.require_authorized(p) for p in roots}, key=str))
        identity = "\n".join(os.path.normcase(str(p)) for p in self.roots)
        self.path = (storage or cache_directory()) / (sha256(identity.encode("utf-8")) + ".sqlite3")
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _authorize(self):
        for root in self.roots:
            self.files.require_authorized(root)

    @contextmanager
    def connect(self):
        self._authorize()
        db = sqlite3.connect(self.path, timeout=15)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY, stamp TEXT, hash TEXT, metadata TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS state(key TEXT PRIMARY KEY, value TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS directories(path TEXT PRIMARY KEY)")
        try:
            db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS search USING fts5(path UNINDEXED, terms)")
        except sqlite3.OperationalError:
            pass
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def _fts(db):
        try:
            db.execute("SELECT rowid FROM search WHERE search MATCH ? LIMIT 1", ("__capability_probe__",)).fetchall()
            return True
        except sqlite3.OperationalError:
            return False

    def clear(self):
        with self.connect() as db:
            db.execute("DELETE FROM files")
            db.execute("DELETE FROM directories")
            if self._fts(db):
                db.execute("DELETE FROM search")

    def sync(self, progress=lambda text: None, cancelled=lambda: False):
        self._authorize()
        scanned = parsed = skipped = 0
        seen = set()
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            for path in self.files.iter_files(self.roots):
                if cancelled():
                    raise FileAccessError("Repository indexing cancelled.")
                self.files.require_authorized(path)
                key = str(path)
                scanned += 1
                try:
                    stat = path.stat()
                    stamp = f"4:{stat.st_mtime_ns}:{stat.st_ctime_ns}:{stat.st_size}:{stat.st_ino}"
                    old = db.execute("SELECT stamp FROM files WHERE path=?", (key,)).fetchone()
                    if old and old[0] == stamp:
                        seen.add(key)
                        continue
                    if stat.st_size > MAX_PARSE_BYTES:
                        metadata = {"language": path.suffix.lstrip("."), "parser": "size limit", "symbols": [], "references": [], "imports": [], "exports": [], "urls": [], "syntax_errors": False}
                        digest = ""
                        skipped += 1
                    else:
                        raw = self.files.read_bytes(path)
                        metadata = analyze(path, decode_text(raw).text)
                        digest = sha256(raw)
                    if path.stat().st_mtime_ns != stat.st_mtime_ns or path.stat().st_size != stat.st_size:
                        raise FileAccessError(f"File changed during indexing: {path}")
                    db.execute("INSERT OR REPLACE INTO files VALUES(?,?,?,?)", (key, stamp, digest, json.dumps(metadata, ensure_ascii=False)))
                    if self._fts(db):
                        db.execute("DELETE FROM search WHERE path=?", (key,))
                        terms = key + " " + " ".join(s["signature"] for s in metadata["symbols"]) + " " + " ".join(r["name"] for r in metadata["references"])
                        db.execute("INSERT INTO search VALUES(?,?)", (key, terms))
                    seen.add(key)
                    parsed += 1
                except (OSError, FileAccessError):
                    # Inaccessible or unstable sources must not retain stale facts.
                    db.execute("DELETE FROM files WHERE path=?", (key,))
                    if self._fts(db):
                        db.execute("DELETE FROM search WHERE path=?", (key,))
                    skipped += 1
                if scanned % 50 == 0:
                    progress(f"Indexing repository... {scanned} files checked, {parsed} updated.")
            if cancelled():
                raise FileAccessError("Repository indexing cancelled.")
            db.execute("DELETE FROM directories")
            for directory in self.files.iter_directories(self.roots):
                if cancelled():
                    raise FileAccessError("Repository indexing cancelled.")
                db.execute("INSERT OR IGNORE INTO directories VALUES(?)", (str(directory),))
            for (key,) in db.execute("SELECT path FROM files").fetchall():
                if key not in seen:
                    db.execute("DELETE FROM files WHERE path=?", (key,))
                    if self._fts(db):
                        db.execute("DELETE FROM search WHERE path=?", (key,))
            db.execute("INSERT OR REPLACE INTO state VALUES('last_scan',?)", (json.dumps({"files": scanned, "updated": parsed, "skipped": skipped}),))
        progress(f"Repository indexed: {scanned} files, {parsed} updated, {skipped} skipped.")
        return {"files": scanned, "updated": parsed, "skipped": skipped}

    def records(self):
        with self.connect() as db:
            for path, digest, metadata in db.execute("SELECT path,hash,metadata FROM files ORDER BY path"):
                self.files.require_authorized(path)
                yield Path(path), digest, json.loads(metadata)

    def status(self):
        with self.connect() as db:
            return {"files": db.execute("SELECT count(*) FROM files").fetchone()[0], "directories": db.execute("SELECT count(*) FROM directories").fetchone()[0], "fts5": self._fts(db)}

    def related(self, path: Path, metadata: dict, allowed: set[Path]):
        """Resolve only literal local import candidates; call names are never semantic proof."""
        result = []
        for item in metadata["imports"]:
            text = item["text"]
            modules = re.findall(r"[\"'](\.[^\"']+)[\"']", text)
            match = re.match(r"from\s+([.\w]+)\s+import", text)
            if match:
                modules.append(match.group(1).replace(".", "/") if not match.group(1).startswith(".") else "./" + match.group(1).lstrip(".").replace(".", "/"))
            for module in modules:
                base = (path.parent / module).resolve()
                for candidate in [base, *[Path(str(base) + suffix) for suffix in (".py", ".ts", ".tsx", ".js", ".jsx")], base / "__init__.py", base / "index.ts", base / "index.js"]:
                    if candidate in allowed and self.files.is_authorized(candidate):
                        result.append({"path": str(candidate), "line": item["line"], "relation": "literal import candidate"})
        return result

    def context(self, prompt, budget, snapshots, progress=lambda text: None, cancelled=lambda: False):
        self.sync(progress, cancelled)
        terms = self.files._search_terms(prompt)
        hits = CodeSearch(self.files).search(terms, self.roots, limit=80, cancelled=cancelled)
        scores = {}
        for hit in hits:
            scores[hit["path"]] = scores.get(hit["path"], 0) + 4
        # FTS is optional. The deterministic ranking and text search remain available without it.
        with self.connect() as db:
            if terms and self._fts(db):
                query = " OR ".join('"' + t.replace('"', '""') + '"' for t in terms)
                for (path,) in db.execute("SELECT path FROM search WHERE search MATCH ? LIMIT 40", (query,)):
                    scores[path] = scores.get(path, 0) + 3
        candidates = []
        for path, digest, metadata in self.records():
            score = scores.get(str(path), 0) + sum(8 for term in terms if term.casefold() in path.name.casefold()) + sum(10 for s in metadata["symbols"] if any(t.casefold() in s["name"].casefold() for t in terms))
            heapq.heappush(candidates, (score, str(path), digest, metadata))
            if len(candidates) > 24:
                heapq.heappop(candidates)
        records = {Path(p): (digest, meta) for score, p, digest, meta in candidates}
        ranked = [Path(p) for score, p, digest, meta in sorted(candidates, key=lambda item: (-item[0], item[1]))]
        selected = ranked[:12]
        if not hits and not any(item[0] > 0 for item in candidates) and not re.search(r"(?i)repository|repositorio|folder|carpeta|module|m[oó]dulo|project|proyecto|analiz|summar|resum", prompt):
            selected = []
        for path in list(selected):
            for relation in self.related(path, records[path][1], set(records)):
                candidate = Path(relation["path"])
                if candidate not in selected and len(selected) < 18:
                    selected.append(candidate)
        budget = max(1000, budget)
        output = ["Repository map (syntax and lexical candidates, not proven semantic references):\n"]
        with self.connect() as db:
            directories = [row[0] for row in db.execute("SELECT path FROM directories ORDER BY path LIMIT 20")]
        output.append(("Directories: " + ", ".join(directories) + "\n")[:min(1200, budget // 6)])
        remaining = budget - sum(map(len, output))
        map_remaining = min(self.files.repository_budget, budget // 3)
        for path in selected:
            if cancelled():
                raise FileAccessError("Repository retrieval cancelled.")
            digest, meta = records[path]
            raw = self.files.read_bytes(path)
            if digest and sha256(raw) != digest:
                raise FileAccessError(f"File changed after indexing: {path}. Retry the request.")
            snapshots[path] = sha256(raw)
            lines = decode_text(raw).text.splitlines()
            names = meta["symbols"]
            relevant = [s for s in names if any(t.casefold() in s["name"].casefold() for t in terms)]
            line_hits = [h["line"] for h in hits if h["path"] == str(path)]
            selected_lines = set()
            for symbol in relevant[:3]:
                selected_lines.update(range(symbol["line"] - 1, min(symbol["end_line"], symbol["line"] + 60)))
            for line in line_hits[:5]:
                selected_lines.update(range(max(0, line - 3), min(len(lines), line + 2)))
            if not selected_lines:
                selected_lines.update(range(min(len(lines), 16)))
            section = f"\n### {path}\nLanguage: {meta['language']}; parser: {meta['parser']}; syntax errors: {meta['syntax_errors']}\n"
            signatures = "\n".join(f"{s['line']}: {s['signature'][:160]}" for s in names[:8])[:map_remaining]
            map_remaining -= len(signatures)
            section += signatures
            section += "\nImports: " + "; ".join(i["text"][:160] for i in meta["imports"][:5])
            section += "\nRelated: " + json.dumps(self.related(path, meta, set(records))[:5], ensure_ascii=False)
            section += "\nCalls (binding unresolved): " + json.dumps(meta.get("calls", [])[:5], ensure_ascii=False)
            section += "\nRelevant excerpts only:\n" + "\n".join(f"{i+1}: {lines[i][:400]}" for i in sorted(selected_lines)[:90] if i < len(lines))
            if remaining <= 150:
                break
            output.append(section[:remaining])
            remaining -= len(output[-1])
        progress(f"Found {len(hits)} sampled matches; retrieved {len(output)-2} relevant files.")
        output.append("\nRetrieval is budgeted; omitted files and excerpts are not evidence of absence.")
        return "".join(output)[:budget]


class CodeSearch:
    def __init__(self, files):
        self.files = files
        bundled = Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "Tools" / "rg.exe"
        self.rg = str(bundled) if bundled.is_file() else shutil.which("rg")
        if self.rg and os.name == "nt" and Path(self.rg).suffix.casefold() != ".exe":
            self.rg = None

    def search(self, terms, roots, limit=80, cancelled=lambda: False):
        terms = [term for term in terms if term][:12]
        if not terms:
            return []
        results = []
        candidates = iter(self.files.iter_files(roots))
        while batch := list(islice(candidates, 20)):
            if cancelled():
                raise FileAccessError("Repository search cancelled.")
            batch = [self.files.require_authorized(p) for p in batch]
            rg = self.rg
            # Do not execute a repository-local binary found via PATH.
            if rg and any(self.files._is_within(Path(rg).resolve(), root) for root in self.files.authorized_roots):
                rg = None
            if rg:
                args = [rg, "--no-config", "--json", "--fixed-strings", "--ignore-case", "--no-ignore", "--hidden", "--max-count", "8", "--max-columns", "1000"]
                for term in terms:
                    args.extend(["-e", term])
                args.extend(["--", *map(str, batch)])
                env = {k: v for k, v in os.environ.items() if k != "RIPGREP_CONFIG_PATH"}
                try:
                    proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, shell=False, env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    deadline = time.monotonic() + 15
                    while True:
                        try:
                            raw, _ = proc.communicate(timeout=0.15)
                            break
                        except subprocess.TimeoutExpired:
                            if cancelled() or time.monotonic() > deadline:
                                proc.kill()
                                proc.communicate()
                                if cancelled():
                                    raise FileAccessError("Repository search cancelled.")
                                raise OSError("ripgrep timed out")
                    if proc.returncode not in (0, 1):
                        raise OSError("ripgrep unavailable for this batch")
                    for line in raw.splitlines():
                        event = json.loads(line)
                        if event.get("type") == "match":
                            data = event["data"]
                            path = self.files.require_authorized(data["path"]["text"])
                            if path in batch:
                                results.append({"path": str(path), "line": data["line_number"], "text": data["lines"].get("text", "")[:500]})
                    if len(results) >= limit:
                        return results[:limit]
                    continue
                except (OSError, ValueError, KeyError):
                    pass
            needles = [t.casefold() for t in terms]
            for path in batch:
                self.files.require_authorized(path)
                try:
                    handle = path.open("rb")
                except OSError:
                    continue
                with handle:
                    count = 0
                    for number, raw in enumerate(handle, 1):
                        if cancelled():
                            raise FileAccessError("Repository search cancelled.")
                        if b"\x00" in raw:
                            break
                        try:
                            text = raw.decode("utf-8-sig")
                        except UnicodeDecodeError:
                            text = raw.decode("cp1252", errors="replace")
                        if any(t in text.casefold() for t in needles):
                            results.append({"path": str(path), "line": number, "text": text[:500]})
                            count += 1
                            if count >= 8 or len(results) >= limit:
                                break
                if len(results) >= limit:
                    return results[:limit]
        return results[:limit]


class ContextManager:
    @staticmethod
    def compact(history, max_chars, assistant_turns=8):
        """Keep user requirements verbatim or fail; never summarize model output into facts."""
        users = [{"role": "user", "content": item["content"]} for item in history if item.get("role") == "user"]
        cost = sum(len(item["content"]) for item in users)
        if cost > max_chars:
            raise FileAccessError("Active user requirements exceed the context budget. Narrow this task or start a new chat; no requirements were silently discarded.")
        remaining = max_chars - cost
        kept = {i for i, item in enumerate(history) if item.get("role") == "user"}
        assistants = 0
        for i, item in reversed(list(enumerate(history))):
            if item.get("role") == "assistant" and assistants < assistant_turns and len(item["content"]) <= remaining:
                kept.add(i)
                assistants += 1
                remaining -= len(item["content"])
        return [{"role": item["role"], "content": item["content"]} for i, item in enumerate(history) if i in kept]


def expand_operations(files, changes):
    output = []
    for item in changes:
        kind = item.get("operation")
        if kind == "semantic_rename":
            from LanguageServer import semantic_rename
            output.extend(semantic_rename(files, item))
            continue
        if kind not in {"structural_replace", "edit_symbol"}:
            output.append(item)
            continue
        if not isinstance(item.get("old_text"), str) or not item["old_text"] or not isinstance(item.get("new_text"), str):
            raise FileAccessError("Syntax edits require exact old text and replacement text.")
        path = files._model_path(item.get("path", ""))
        raw = files.read_bytes(path)
        text = normalize_newlines(decode_text(raw).text)
        tree = parse_code(path, text)
        if tree is None or tree.root_node.has_error:
            raise FileAccessError("A valid supported syntax tree is required for this operation.")
        if kind == "edit_symbol":
            symbols = [s for s in analyze(path, text)["symbols"] if s["name"] == item.get("symbol") and (item.get("line") is None or s["line"] == item["line"])]
            if len(symbols) != 1:
                raise FileAccessError("Symbol is missing or ambiguous. Supply its declaration line; no textual fallback was applied.")
            span = symbols[0]
            old = text.encode("utf-8")[span["start"]:span["end"]].decode("utf-8")
            if old != normalize_newlines(item.get("old_text", "")):
                raise FileAccessError("The symbol context no longer matches the proposal.")
        else:
            old = normalize_newlines(item.get("old_text", ""))
            count = sum(node.type == item.get("node_type") and node.text.decode("utf-8") == old for node in walk(tree.root_node))
            if type(item.get("expected_count")) is not int or count != item["expected_count"] or count < 1:
                raise FileAccessError(f"Structural context expected {item.get('expected_count')} nodes, found {count}.")
        # Exact context may occur in strings too. Refuse rather than editing a lexical duplicate.
        expected = 1 if kind == "edit_symbol" else item["expected_count"]
        if text.count(old) != expected:
            raise FileAccessError("Syntax context has lexical duplicates; narrow the exact patch.")
        output.append({"operation": "replace", "path": str(path), "old_text": old, "new_text": item.get("new_text"), "expected_count": expected})
    return output


def inspect_requests(files, roots, requests, budget, snapshots, progress, cancelled):
    if not isinstance(requests, list) or not 1 <= len(requests) <= 6:
        raise FileAccessError("Inspection requires one to six structured requests.")
    output = []
    remaining = budget
    for request in requests:
        if cancelled():
            raise FileAccessError("Inspection cancelled.")
        action = request.get("action")
        if action == "search":
            query = request.get("query")
            if not isinstance(query, str) or not 1 <= len(query) <= 200:
                raise FileAccessError("Invalid repository search query.")
            hits = CodeSearch(files).search([query], roots, limit=30, cancelled=cancelled)
            text = json.dumps(hits, ensure_ascii=False)
            progress(f"Searching repository... {len(hits)} sampled matches found.")
        elif action in {"stat", "list_directory"}:
            from Harness import describe_path
            text = json.dumps(describe_path(files, roots, request.get("path"), action == "list_directory"), ensure_ascii=False)
        elif action in {"read_symbol", "read_section"}:
            path = files.require_authorized(request.get("path", ""))
            files.require_task_scope(path, files.task_scopes or roots)
            raw = files.read_bytes(path)
            digest = sha256(raw)
            if path in snapshots and snapshots[path] != digest:
                raise FileAccessError(f"File changed during retrieval: {path}")
            snapshots[path] = digest
            source = decode_text(raw).text
            lines = source.splitlines()
            start = request.get("line", 1)
            if type(start) is not int or start < 1:
                raise FileAccessError("Invalid section start line.")
            end = start + 80
            if action == "read_symbol":
                metadata = analyze(path, source)
                symbols = [s for s in metadata["symbols"] if s["name"] == request.get("symbol") and ("line" not in request or s["line"] == start)]
                if len(symbols) != 1:
                    text = "Symbol is missing or ambiguous. Choose a declaration line: " + json.dumps(symbols[:12], ensure_ascii=False)
                    output.append(text[:remaining])
                    remaining -= len(output[-1])
                    continue
                start, end = symbols[0]["line"], min(symbols[0]["end_line"] + 1, symbols[0]["line"] + 120)
            text = f"FILE: {path}\n" + "\n".join(f"{i+1}: {lines[i][:500]}" for i in range(start-1, min(len(lines), end-1)))
            progress(f"Reading relevant section: {path.name}:{start}")
        else:
            raise FileAccessError("Unknown inspection action.")
        output.append(text[:max(0, remaining)])
        remaining -= len(output[-1])
        if remaining <= 0:
            break
    return "\n\n".join(output)[:budget]


def validate_syntax(before, after):
    checked = []
    for path, raw in after.items():
        if raw is None or path.suffix.lower() not in GRAMMARS or len(raw) > MAX_PARSE_BYTES:
            continue
        metadata = analyze(path, decode_text(raw).text)
        previous = before.get(path)
        baseline = analyze(path, decode_text(previous).text) if previous else None
        if metadata["syntax_errors"] and (baseline is None or not baseline["syntax_errors"]):
            from EditRecovery import PatchConflict
            text = decode_text(raw).text
            node = parse_code(path, text).root_node
            while not (node.is_error or node.is_missing):
                child = next((c for c in node.children if c.has_error), None)
                if child is None:
                    break
                node = child
            row, col = node.start_point
            excerpt = text.encode("utf8")[max(0, node.start_byte-300):node.start_byte+300]
            raise PatchConflict(f"The proposed edit introduces syntax errors: {path} ({row+1}:{col+1})",
                                "Invalid proposed source nearby:\n" + excerpt.decode("utf8", "replace"))
        if not metadata["syntax_errors"]:
            new_names = Counter((tuple(s["scope"]), s["name"]) for s in metadata["symbols"])
            old_names = Counter((tuple(s["scope"]), s["name"]) for s in baseline["symbols"]) if baseline else Counter()
            if any(count > max(1, old_names[key]) for key, count in new_names.items()):
                raise FileAccessError(f"Potential duplicate declaration in the same syntax scope: {path}")
            checked.append(str(path))
    return {"syntax_passed": checked, "types": "not run", "tests": "not run (execution policy)", "behavior": "not verified"}


def runtime_capabilities():
    with sqlite3.connect(":memory:") as db:
        try:
            db.execute("CREATE VIRTUAL TABLE probe USING fts5(text)")
            fts = True
        except sqlite3.OperationalError:
            fts = False
    grammars = {}
    for suffix, (name, factory) in GRAMMARS.items():
        grammars[name] = Parser(Language(factory())).parse(b"").root_node is not None
    return {"sqlite": sqlite3.sqlite_version, "fts5": fts, "grammars": grammars, "python": sys.version.split()[0]}


def packaged_smoke_check():
    import tempfile
    from FileOperations import FileOperations
    from ChangeHistory import ChangeHistory
    with tempfile.TemporaryDirectory(prefix="QwenCodex-check-") as temporary:
        root = Path(temporary)
        source = root / "source space"
        source.mkdir()
        path = source / "módulo.py"
        original = b"\xef\xbb\xbfdef old():\r\n    return 1\r\n"
        path.write_bytes(original)
        files = FileOperations()
        files.set_working_root(source)
        index = RepositoryIndex(files, [source], root / "cache")
        index.sync()
        symbols = [s for _, _, meta in index.records() for s in meta["symbols"]]
        plan = files.prepare_changes([{"operation": "edit_symbol", "path": str(path), "symbol": "old", "line": 1, "old_text": "def old():\n    return 1", "new_text": "def newer():\n    return 1"}])
        history = ChangeHistory(root / "versions")
        files.apply_changes(plan, history)
        modified = b"newer" in path.read_bytes()
        files.undo(history)
        files.authorization_handler = lambda path, reason: True  # Full-access simulation, only inside this disposable fixture.
        files.task_scopes = (source,)
        (source / ".git").mkdir()
        (source / ".git" / "config").write_bytes(b"[core]\r\n")
        destination = root / "renamed source"
        move = files.prepare_changes([{"operation": "move_directory", "path": str(source), "destination": str(destination)}])
        files.apply_changes(move, history)
        moved = files.working_root == destination and (destination / ".git" / "config").read_bytes() == b"[core]\r\n"
        files.undo(history)
        return {**runtime_capabilities(), "index_symbols": len(symbols), "modified": modified, "restored_exactly": path.read_bytes() == original,
                "moved_working_root": moved, "restored_working_root": files.working_root == source, "restored_git_metadata": (source / ".git" / "config").read_bytes() == b"[core]\r\n"}

# Repository Intelligence implementation

## Existing architecture inspected

The development environment is Python 3.12.10 on Windows 10 x64, with PySide6/Qt 6.12.0. Python 3.11+ remains the source requirement. The UI is native Qt/QSS. `OllamaClient` uses standard-library HTTP/NDJSON streaming to localhost, temperature 0.15, `think=false`, bounded output and Qt worker signals. No inference provider was added.

`FileOperations` is the file authority: authorized roots, protected paths, symlink/junction checks, text decoding, previews, expected hashes and atomic replacement. `TaskLedger` is the only durable block queue (JSON plus readable Task.md). `ChangeHistory` is the before/after journal and undo/recovery engine. `Workspace` owns the existing installation-local chats/settings/explicit project notes. `ChatWindow` owns approval decisions and background workers. PyInstaller and Inno Setup remain the packaging tools.

The existing `needs_approval` policy remains authoritative: Ask reviews each change; Approve for me automatically applies safe edits but asks for folder moves/clones/external access; Full access automatically grants the paths needed by supported operations. Other modes pause the worker, ask on the Qt UI thread, and continue the same operation when permission is granted. None grants arbitrary shell execution. This implementation adds no topic filters, moderation services, response rewriting, telemetry or cloud requests.

## Index, search and context

`RepositoryIntelligence.py` combines the related index, search, syntax and context responsibilities. SQLite databases live at `%LOCALAPPDATA%/QwenCodex/Indexes/<scope-hash>.sqlite3`, outside source repositories. Clearing an index does not delete chats, notes or versions. Existing storage needs no migration; new history/settings fields are additive and old entries remain readable.

Each scan enumerates only task-authorized paths. Size, nanosecond modification/creation metadata and file identity invalidate changed entries; changed text is hashed and parsed. Unchanged files are not reread/reparsed. Deleted, inaccessible and unstable entries are invalidated; a cancelled scan rolls back its database transaction. Caches are never permission grants. Every lookup/read rechecks `FileOperations` authorization. Dependency/generated/cache directories, binary files, symbolic links and junctions are excluded during normal traversal. Explicit selected generated files may be read if the existing file policy allows them; protected Git/runtime paths remain protected.

The cache records files, directories, language, syntax status, declaration ranges/signatures, identifier references, imports/exports, literal local-import candidates, dependency strings, URLs and textual paths. FTS5 indexes names/signatures when available; fixed text searches and deterministic ranking work without FTS5. File bodies and model conversations are not stored as repository facts. User-written repository notes stay in Workspace and are included only when the current chat enables them.

Tree-sitter grammars are bundled for Python, JavaScript/JSX, TypeScript/TSX, C/C++, JSON, HTML and CSS. Vue/Astro and other formats fall back to text; embedded script semantics are not claimed. Parsing is bounded to 2 MB per file. Larger supported text remains eligible for the existing bounded literal batches. Identifier matches and module candidates are explicitly labelled lexical/syntactic; the index does not infer guaranteed bindings.

Search invokes installed/bundled ripgrep with fixed arguments, no shell/configuration, explicit authorized files and bounded batches. If absent, failing or timed out, Python streams text instead. Repository-local executables found via PATH are rejected. No tools or grammars are downloaded during normal application use.

Retrieval ranks files from source hits, names and optional FTS, expands literal import candidates and includes bounded signatures/sections. The map has a configurable estimated token budget. Qwen can request up to four additional structured inspection rounds (`search`, `read_symbol`, `read_section`, `stat`, `list_directory`), each scope checked and budgeted. A hash change during retrieval aborts the proposal. Normal greetings do not inject arbitrary source excerpts. Recent assistant text is compacted by dropping old assistant messages; user requirements are retained verbatim and chronologically. If those requirements cannot fit, the app stops explicitly rather than silently discarding constraints. New chats still have no previous conversation or implicit project notes.

## Edits, approval and validation

Existing literal replacements/patches/file moves are reused. `structural_replace` requires an exact syntax-node type/text/count. `edit_symbol` requires a unique declaration (line disambiguates equal names) plus exact old content. Both become context-checked existing edits. Invalid/new syntax errors are rejected where a clean supported baseline exists. A structural match with lexical duplicates is refused rather than changing unrelated strings/comments.

`semantic_rename` is optional. Python `pylsp` and C/C++ `clangd` are detected locally, never installed automatically. They are disabled by default. Enabling the small Context settings option follows `needs_approval(..., external=True)`: Full access authorizes it automatically; other modes ask. The model never supplies executable paths or command arguments. Only the fixed detected server can start, against an isolated bounded copy of task-authorized source text, with no repository configuration copied. Server client-side actions are refused. Versioned source snapshots, local URI allowlists, UTF-16 ranges, overlap checks and collision checks validate WorkspaceEdits before converting them to existing diffs. Missing support yields an explicit failure, never a silent global replacement. TypeScript/JavaScript LSP adapters are not supplied. Language servers are optional trusted native programs, not an OS sandbox.

The task scope is captured in each prepared plan and checked again at execution as well as authorization. New source writes preserve the original decoder/BOM/newline policy. Existing journal backups precede mutation; writes and deletions are checked, results are hashed, and supported syntax is checked during preparation. Literal queues also search residual matches. A syntax pass is not evidence of preserved behavior. Type checks and repository test commands are not automatically run because the current execution policy does not grant project command execution. Results explicitly distinguish applied changes, syntax checks, and unperformed behavior/type/test checks.

Every TaskLedger batch carries its existing task ID into ChangeHistory. Undo preflights the latest content of the whole logical operation and restores the earliest versions as one unit, including files edited in several blocks. An interrupted grouped undo retains a durable coordinator entry; recovery accepts only known initial/final states and refuses unrelated edits. Completed batch hashes remain auditable. Cancellation stops pending search/index/retrieval/review work; an already executing write transaction finishes or rolls back before returning.

Activity remains the existing signal/status line and represents actual tool events. Mechanical renames scan/hash every source but only send one representative usage window per rename group to Qwen. All bounded diffs remain collapsible within one task reply, with saved version IDs for reopening after restart. Final output aggregates affected files, literal counts and validation limits.

## Packaging and verification

`--check-runtime=<json>` probes Qt, SQLite FTS5 and every bundled grammar. `--check-repository=<json>` creates a disposable Unicode/space-path fixture, indexes it, applies an exact symbol edit and checks byte-for-byte undo with BOM/CRLF. The build runs these probes before generating the installer. Model availability/inference is tested separately against the existing local Ollama runtime. No destructive test targets a user's repository.

## References and distribution

Ideas reviewed, without copying application code:

- [Aider repository maps](https://aider.chat/docs/repomap.html): compact symbol maps and relevant source retrieval.
- [Tree-sitter Python API](https://tree-sitter.github.io/py-tree-sitter/): syntax trees and byte ranges.
- [Serena](https://github.com/oraios/serena): symbol-oriented retrieval; conceptual reference only, no GPL application components incorporated.
- [ripgrep](https://github.com/BurntSushi/ripgrep): bounded local text search.
- [ast-grep](https://github.com/ast-grep/ast-grep), [ts-morph](https://github.com/dsherret/ts-morph), [LSP](https://microsoft.github.io/language-server-protocol/): structural edits vs compiler/server semantic operations.
- [Qwen Code](https://github.com/QwenLM/qwen-code), [OpenCode](https://github.com/anomalyco/opencode), [Repomix](https://github.com/yamadashy/repomix): finite tools, compact context and selective source representation.

Only Tree-sitter and the pinned grammar wheels are new required third-party dependencies. Their original MIT notices are copied from installed wheel metadata into `Licenses` in the distribution. No second Qt binding, Node, WSL, Docker, vector database, remote server or agent framework was introduced.

Working-folder moves request authorization through the same file access gateway. Complete directory snapshots may include Git metadata and dependencies as inert data. Private application storage, drive roots, links/junctions, destination collisions and the existing backup size limit are still checked. The working path follows the move and its undo; no task is tested against the real user repository.

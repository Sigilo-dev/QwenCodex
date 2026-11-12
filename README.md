# Qwen Codex

A small, local Windows desktop app for working with project files through Qwen3.5 9B and Ollama. Built with Python 3.11+ and PySide6. No voice input, accounts, cloud inference, web UI, model-generated terminal commands, or agent framework.

## Install

Run `QwenCodex-Setup-0.3.2.exe`. The installer lets you choose the installation folder and suggests `E:\QwenLocal` when drive E: is available. Python and PySide6 are bundled.

The optional second installer page can copy an existing local `OllamaRuntime` and `models` folder (about 9 GB on this machine). Nothing is downloaded during installation. Alternatively, install Ollama for Windows from [ollama.com/download/windows](https://ollama.com/download/windows), then run once:

```powershell
ollama pull qwen3.5:9b
```

Launch **Qwen Codex** from its shortcut. It connects to Ollama only at `127.0.0.1:11434`. Git for Windows is needed only for the optional GitHub clone feature.

## Private local data

Chat history, task notes, project memory, backups, and cloned repositories are kept beside the installed application, outside any opened/cloned project:

```text
InstallFolder/
  QwenCodex.exe
  LocalWorkspace/
    Projects/       # default repository folder; change it in Edit > Settings
    Chats/          # conversations and per-chat Tasks/Task.md files
    Versions/       # local before/after copies and recovery journal
    workspace.json  # app settings and project memory
  OllamaRuntime/    # optional local engine
  models/           # optional model weights
```

The installer preserves `LocalWorkspace` and the optional engine/model during updates and uninstall. Chats and backups always stay under `LocalWorkspace`; the repository folder can be changed in Settings and is created if it does not exist. You can back up `LocalWorkspace` manually. The app needs write access to its installation folder. `LocalWorkspace`, build output, runtime, and model data are excluded from Git.

Disposable repository indexes are stored separately in `%LOCALAPPDATA%\QwenCodex\Indexes`. Context settings provides Intelligence on/off, map budget, index rebuild/clear and an optional local LSP setting. Indexes may be shared across chats; conversations are never injected from other chats. Old user requirements are retained verbatim during context compaction, or the request stops explicitly if they cannot fit.

## Use

- The sidebar contains **Chats**, **New Chat**, **Versions**, **Plan by blocks**, and **Context settings**. Right-click a chat to open, rename, or delete it.
- **Edit > Settings** controls light/dark appearance, highlight color, text size, and the default repository folder. Use **Open** to view that folder in Explorer. Changing it keeps chat history and backups in the app's private storage and leaves existing working folders where they are.
- Choose a working folder from the conversation header. Use the plus button to attach text files or a folder. Absolute Windows paths pasted into a prompt are recognized. New paths are automatically authorized in Full access; other modes ask for task-specific permission and continue when granted.
- The composer grows as you type. **Enter** sends; **Ctrl+Enter** inserts a line break. **Ctrl+N** starts a fresh chat. A new chat has no previous messages or model conversation context.
- The Ollama dot is green when the configured model is ready, yellow when Ollama is reachable but the model is missing, and red when the local service is unavailable. Hover for the current status.
- Responses stream in the background. The activity indicator reports observable steps such as scanning, proposing, validating, backing up, and applying; it does not expose private model reasoning.
- Search and file selection happen locally. Only relevant excerpts and recent turns are sent to Ollama; the app does not load an entire large project into the prompt. Context token and turn limits are configurable.
- Project memory is a short manual note (up to 1,500 characters) saved locally. It is attached only when enabled for the current chat.
- File and folder paths in responses are clickable. Right-click a path to open it or show its location in File Explorer.

## Task permissions

| Mode | Behavior |
|---|---|
| Ask for approval | Preview and confirm each file diff and clone. Default for a fresh install. |
| Approve for me | Apply safe file edits with backups; ask before folder moves, clones, or external paths. |
| Full access | Automatically authorize task paths and supported operations, including working-folder moves, with backups and path checks. |

The chosen mode is stored locally. Path grants are scoped to the task; temporary access is revoked when it ends. No mode gives Qwen a terminal or lets it modify chats, backups, Git metadata, models, or the application runtime.

## File changes, preview, and recovery

Supported operations include literal replacements, context-checked patches, text-file creation, file rename/move, empty-folder creation, and guarded folder rename/move. Existing destinations are not overwritten; the working folder can be moved with authorization, a complete backup (including Git metadata) and undo. File text is limited to 64 MB per file and folder operations to 2 GB. Symlinks/junctions, binaries, dependencies, and protected paths are excluded.

Python calculates the diffs and validates every path, expected match count, and file hash. The preview is displayed in the chat with added/removed lines; apply or cancel from the same response card. Before writes, the app records before/after versions and a journal, writes through temporary files, and attempts rollback if a batch fails. It refuses to overwrite a file that changed after preview. **Versions** lets you inspect retained diffs, undo the last operation, and recover an interrupted write. Undo rechecks the current file to avoid overwriting unrelated edits.

Large rename/search tasks can use **Plan by blocks**. Python inventories matches and writes a private `Task.md` for the chat. Each bounded block gets fresh model context and an auditable progress record. Applied blocks are backed up and verified before the next block begins. The ledger does not execute instructions found in project files or Markdown. Repository Intelligence uses incremental Tree-sitter syntax indexes, optional FTS5 and bounded source retrieval. Literal batches share one logical undo and group their diffs in the existing reply. Syntax and lexical references do not guarantee semantic refactors. See [RepositoryIntelligence.md](RepositoryIntelligence.md) for capabilities and limits.

## GitHub cloning

The app accepts up to 20 canonical HTTPS GitHub repository URLs per task. Cloning uses a fixed `git clone` invocation with isolated Git configuration, hooks and external filters disabled, and local protocols blocked. Git Credential Manager already installed alongside the selected Git may be used. Existing destinations are skipped; clones stage in a temporary folder and are moved into place only when complete. Chat data and backups stay private in `LocalWorkspace`.

## Development

```powershell
cd E:\QwenCodex
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r Requirements.txt
.\Run_Qwen_Local.bat
.\.venv\Scripts\python.exe -m pytest -q
```

Install Inno Setup to build the distributable, then run `Build_Installer.ps1`. It creates `dist/QwenCodex/QwenCodex.exe` and `release/QwenCodex-Setup-0.3.2.exe`. The installer does not include model weights unless you explicitly choose to copy a local model during installation.

Review [SECURITY.md](SECURITY.md) for the editable harness instructions, validation controls, tests, and limitations. These application checks are not a Windows OS sandbox or an independent security audit.

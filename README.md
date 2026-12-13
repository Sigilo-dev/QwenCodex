# Qwen Codex

Windows desktop coding assistant with PySide6, Python 3.11+ and local Ollama inference. The default model is [DeepSeek-V4-Pro-Qwen3.5-9B-UNCENSORED-heretic](https://huggingface.co/mradermacher/DeepSeek-V4-Pro-Qwen3.5-9B-UNCENSORED-heretic-GGUF), quantization Q5_K_M. The Ollama name is `qwencodex-deepseek:q5_k_m`.

## Project workflows in 0.5.0

- **One-file HTML** — Try "Crea en mi escritorio una web de Gush en un solo archivo HTML con CSS y JS". Windows supplies the desktop path. The model writes a document in memory, independently of the JSON tool protocol. The app checks page structure, inline scripts and anchor targets and retries invalid drafts up to twice. It verifies the saved bytes. These static checks do not guarantee browser behavior or accurate copy.
- **Project-wide JS and TS names** — Try "Clona https://github.com/rbbydotdev/photocn y renombra todas las funciones de la fork con el prefijo bend-photo". The compiler indexes named function declarations, named function expressions and directly assigned arrow functions. Hooks keep their use prefix. Existing public names remain available for callers. Class methods, object methods, anonymous callbacks, generated artifacts and string-based references are outside the rename. A fork request can also rename a matching workspace package and update its imports. It does not publish a fork or rename the checkout directory. Check the diff and run the project's own tests before release.
- **Sequential work** — Use one numbered instruction per line starting with "1. Crea ...", "2. Modifica ...". Each step gets a fresh view of local files after the preceding change is applied. A rejected or failed write stops the sequence. A conflicting text patch gets one repair attempt on the original targets.

For local development, run npm ci --prefix Compiler --ignore-scripts before testing. The Windows build packages TypeScript 5.9.3. Bulk function renaming uses Node.js installed in the default Program Files location. It runs the fixed local helper over virtual files without running code from the selected project.

## Install from source

Install Git for Windows, Python and [Ollama for Windows](https://ollama.com/download/windows). Start Ollama on 127.0.0.1:11434 and run these commands from the checkout.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r Requirements.txt
.\Install-Model.ps1
.\Run_Qwen_Local.bat
```

The one-time installer resumes the 6,642,546,528-byte GGUF download in `downloads/`, verifies its SHA-256 and imports it into the running Ollama server. Allow space for the download and the imported weights. For a bundled engine, run its server with `OLLAMA_MODELS` set to the checkout's `models` directory and use `.\Install-Model.ps1 -Ollama .\OllamaRuntime\ollama.exe`. Only one server can own port 11434. The app uses the server already listening there.

## GPU and context

The bundled Ollama server requests Flash Attention, an 8-bit KV cache and one inference slot to avoid allocating multiple contexts. Ollama places layers according to available VRAM. A larger context may require some CPU/RAM placement. An already running external server keeps its own configuration. The model label reports the GPU share from /api/ps when loaded. Hover for the allocation and context length. These measurements exclude general process memory.

The composer displays the last measured input plus output tokens for this chat, the loaded window from /api/ps (or the configured size when unloaded), and the model maximum from /api/show. Hover for the breakdown. Context settings accepts up to the reported model maximum. Increasing the active window can raise memory use considerably.

## Independent chats and tool limits

1. Choose a project and type an analysis request. Click **Queue analysis** instead of Enter. Continue working or queue another review. Each task uses its own client, authorized project and message history. Project notes and previous chats are excluded.
2. One background task runs at a time, in submission order, with up to 12 pending and running tasks combined. Right-click a pending chat to cancel. Keep the app open until the queue finishes. An interrupted process does not resume jobs automatically.
3. In the main chat, right-click a **[Ready]** chat and select **Import result into current chat**. This adds its bounded report once. Send the follow-up edit in the foreground. Background jobs can inspect code and suggest changes but cannot apply edits or clone.

This native implementation draws on [Hermes Agent](https://hermes-agent.nousresearch.com/) for isolated conversations. The local controller handles tool calls without a shell. It recognizes repeated requests across reordered batches, compares evidence and allows up to four rounds. On repetition it limits the next response to a summary. Invalid operations fail closed. See [SECURITY.md](SECURITY.md) for the Aider and OpenHands design references.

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
| Approve for me | Apply safe file edits with backups; ask before copies, folder moves, clones, or external paths. |
| Full access | Automatically authorize task paths and supported operations, including working-folder moves, with backups and path checks. |

The chosen mode is stored locally. Path grants are scoped to the task; temporary access is revoked when it ends. No mode gives Qwen a terminal or lets it modify chats, backups, Git metadata, models, or the application runtime.

## File changes, preview, and recovery

Supported operations include literal replacements, context-checked patches, text-file creation, file rename/move, empty-folder creation, and guarded folder rename/move. In review modes, existing destinations are preserved. The working folder can be moved with authorization, a complete backup (including Git metadata) and undo. File text is limited to 64 MB per file and folder operations to 2 GB. Text edits exclude binaries. To copy bytes or a directory tree, ask for one source and an exact new destination with an existing parent, e.g. `Copy src to src-backup`. The copy preserves empty folders. Trees containing symlinks, junctions, .git, node_modules, .venv or protected storage are rejected. Undo checks for changes before removing the copy.

Full access supports overwriting files, creating missing parent folders and removing requested groups of files or project subfolders. Each batch has a verified backup. Folder removal archives the original on the same volume as Versions. Use Versions → Undo last change once per batch. Review mode is the default on new installations.

In the other modes, name the exact file and request its removal explicitly. The app reads and hashes it before inference. Unverified deletions are excluded and reported. Independent creations can continue with separate folder and file previews.

Python calculates the diffs and validates every path, expected match count, and file hash. The preview is displayed in the chat with added/removed lines; apply or cancel from the same response card. Before writes, the app records before/after versions and a journal, writes through temporary files, and attempts rollback if a batch fails. It refuses to overwrite a file that changed after preview. **Versions** lets you inspect retained diffs, undo the last operation, and recover an interrupted write. Undo rechecks the current file to avoid overwriting unrelated edits.

Large rename/search tasks can use **Plan by blocks**. Python inventories matches and writes a private `Task.md` for the chat. Each bounded block gets fresh model context and an auditable progress record. Applied blocks are backed up and verified before the next block begins. The ledger does not execute instructions found in project files or Markdown. Repository Intelligence uses incremental Tree-sitter syntax indexes, optional FTS5 and bounded source retrieval. Literal batches share one logical undo and group their diffs in the existing reply. Syntax and lexical references do not guarantee semantic refactors. See [RepositoryIntelligence.md](RepositoryIntelligence.md) for capabilities and limits.

## GitHub cloning

The app accepts up to 20 canonical HTTPS GitHub repository URLs per task. Cloning uses a fixed `git clone` invocation with isolated Git configuration, hooks and external filters disabled, and local protocols blocked. Git Credential Manager already installed alongside the selected Git may be used. Use a new or existing parent directory, e.g. `Clona https://github.com/Sigilo-dev/QwenCodex en "E:\My Projects"`. Missing parent directories are created after approval. With multiple paths, label the intended base as "Original clonado: E:/Repos/{nombre-repo}". The real repository name replaces the final placeholder. Any separate working-copy path is ignored during cloning. For a combined request, separate the next task with a conjunction, punctuation or a line break. For example, use "Clona https://github.com/Sigilo-dev/QwenCodex en E:/Mis proyectos y cambia el título de README.md". The clone confirmation covers downloading and inspecting the new project. Edits still follow the chosen approval mode. Each destination gets a separate check. Matching HTTPS and GitHub SSH origins count as ready. Only missing repositories are downloaded. Conflicting destinations are excluded while verified projects continue. Cancellation stops the chain. For sequential changes, use numbered lines such as "2. Crea ..." and "3. Cambia ...". The next step starts after the preceding change is verified. Identical file creations and existing directories are skipped. Differing files are preserved. A single successful clone becomes the working folder. The worker checks fatal output even with exit code zero, verifies HEAD and the origin URL, and attempts each destination once. Existing destinations are skipped. Clones stage in a temporary folder and are moved into place only when complete. Chat data and backups stay private in `LocalWorkspace`.

## Development

```powershell
cd E:\QwenCodex
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r Requirements.txt
.\Run_Qwen_Local.bat
.\.venv\Scripts\python.exe -m pytest -q
```

Install Inno Setup to build the distributable, then run `Build_Installer.ps1`. It creates `dist/QwenCodex/QwenCodex.exe` and `release/QwenCodex-Setup-0.5.0.exe`. The installer does not include model weights unless you explicitly choose to copy a local model during installation.

Review [SECURITY.md](SECURITY.md) for the editable harness instructions, validation controls, tests, and limitations. These application checks are not a Windows OS sandbox or an independent security audit.

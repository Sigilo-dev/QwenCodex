"""Local status indicators and non-blocking Git actions."""
import ctypes
import os
import shutil
from pathlib import Path
from Overlays import MessageBox as QMessageBox, FileDialog as QFileDialog
from PySide6.QtCore import QProcess, QProcessEnvironment, QTimer, Qt, QRectF, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QToolButton, QHBoxLayout, QVBoxLayout, QFrame, QScrollArea, QWidget,
                               QLineEdit, QPlainTextEdit, QPushButton,
                               QLabel, QListWidget, QListWidgetItem)


class Dial(QToolButton):
    def __init__(self, icon, label):
        super().__init__()
        self.glyph = icon
        self.setAccessibleName(label)
        self.setFixedSize(40, 40)
        self.setObjectName("dial")
        self.set_values(None, None, label)

    def set_values(self, primary, secondary, detail):
        self.values = primary, secondary
        self.setToolTip(detail)
        self.setAccessibleDescription(detail)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        for i, val in enumerate(self.values):
            inset = 4 + i * 4
            ring = QRectF(inset, inset, 40 - inset * 2, 40 - inset * 2)
            p.setPen(QPen(QColor("#464646"), 2))
            p.drawEllipse(ring)
            if val is not None:
                p.setPen(QPen(QColor(("#bdbdbd", "#67adfa")[i]), 2.4,
                              Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawArc(ring, 90 * 16, -round(5760 * min(1, max(0, val))))
        self.glyph.paint(p, 13, 13, 14, 14)
        p.end()


class Monitor(QFrame):
    def __init__(self, owner, icon):
        super().__init__()
        self.owner = owner
        self.previous = None
        self.gpu = self.vram = None
        self.context = Dial(icon("gauge"), "Context")
        self.hardware = Dial(icon("cpu"), "CPU / GPU")
        self.speed = Dial(icon("zap"), "Tokens/s")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(owner._icon_button("settings", "Settings", owner.open_settings))
        layout.addStretch()
        for dial in (self.context, self.hardware, self.speed):
            layout.addWidget(dial)
            dial.clicked.connect(lambda checked=False, d=dial: self.details(d))
        self.smi = QProcess(self)
        self.smi.finished.connect(self.read_gpu)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.sample)
        self.timer.start(3000)

    def details(self, dial):
        if dial == self.context:
            self.owner.open_context_settings()
        else:
            QMessageBox.information(self.owner, dial.accessibleName(), dial.toolTip())

    def read_gpu(self, code, status):
        self.gpu = self.vram = None
        data = bytes(self.smi.readAllStandardOutput()).decode(errors="replace")
        if code == 0 and data.strip():
            try:
                self.gpu, used, total = map(int, data.splitlines()[0].split(","))
                self.vram = f"{used/1024:.1f} / {total/1024:.1f} GB"
            except ValueError:
                pass

    def sample(self):
        if not self.owner.isVisible() or os.name != "nt":
            return
        kernel = ctypes.windll.kernel32
        idle, system, user = [ctypes.c_ulonglong() for _ in range(3)]
        cpu = None
        if kernel.GetSystemTimes(*map(ctypes.byref, (idle, system, user))):
            now = idle.value, system.value + user.value
            if self.previous and now[1] > self.previous[1]:
                cpu = 1 - (now[0]-self.previous[0]) / (now[1]-self.previous[1])
            self.previous = now
        memory = (ctypes.c_ulonglong * 8)()
        memory[0] = ctypes.sizeof(memory)
        ram = "—"
        if kernel.GlobalMemoryStatusEx(ctypes.byref(memory)):
            ram = f"{(memory[1]-memory[2])/2**30:.1f} / {memory[1]/2**30:.1f} GB"
        smi = shutil.which("nvidia-smi")
        if smi and self.smi.state() == QProcess.ProcessState.NotRunning:
            self.smi.start(smi, ["--query-gpu=utilization.gpu,memory.used,memory.total", "--format=csv,noheader,nounits"])
        usage = f"{cpu:.0%}" if cpu is not None else "—"
        gpu = f"{self.gpu}%" if self.gpu is not None else "—"
        self.hardware.set_values(cpu, self.gpu / 100 if self.gpu is not None else None,
            f"CPU  {usage}     GPU  {gpu}\nRAM  {ram}\nVRAM  {self.vram or '—'}")

    def render(self, chat, limit, used, details):
        self.context.set_values(used / limit if limit and used is not None else None, None, details)
        samples = [(m["eval_count"], m["eval_duration"] / 1e9) for m in chat.get("diagnostics", [])
                   if m.get("eval_count") and m.get("eval_duration", 0) and m["eval_duration"] > 0]
        if not samples:
            self.speed.set_values(None, None, "Sin mediciones de generación")
            return
        avg = sum(n for n, t in samples) / sum(t for n, t in samples)
        peak = max(n/t for n, t in samples)
        self.speed.set_values(avg / peak, None,
            f"Promedio  {avg:.1f} tokens/s\nMejor llamada  {peak:.1f} tokens/s\nÚltimas {len(samples)} llamadas medidas")


class ToolPage(QFrame):
    def __init__(self, owner, title, icon, description):
        super().__init__(owner)
        self.owner = owner
        self.setObjectName("content")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = self.scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(scroll)
        canvas = QWidget()
        scroll.setWidget(canvas)
        columns = QHBoxLayout(canvas)
        columns.setContentsMargins(30, 28, 30, 24)
        column = QWidget()
        column.setMaximumWidth(958)
        columns.addWidget(column, 1)
        body = QVBoxLayout(column)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(12)
        heading = QHBoxLayout()
        symbol = QLabel()
        symbol.setPixmap(owner.glyph(icon).pixmap(28, 28))
        heading.addWidget(symbol)
        label = QLabel(title)
        label.setObjectName("pageTitle")
        heading.addWidget(label, 1)
        heading.addWidget(owner._icon_button("x", "Return to chat", lambda: owner.show_chat()))
        body.addLayout(heading)
        hint = QLabel(description)
        hint.setWordWrap(True)
        hint.setObjectName("pageHint")
        body.addWidget(hint)
        card = QFrame()
        card.setObjectName("toolCard")
        body.addWidget(card, 1)
        self.body = QVBoxLayout(card)
        self.body.setContentsMargins(22, 22, 22, 22)
        self.body.setSpacing(12)
        self.confirmation = QFrame()
        actions = QHBoxLayout(self.confirmation)
        actions.setContentsMargins(0, 0, 0, 0)
        self.question = QLabel()
        self.question.setTextFormat(Qt.TextFormat.PlainText)
        self.question.setWordWrap(True)
        actions.addWidget(self.question, 1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.dismiss)
        actions.addWidget(cancel)
        self.accept_button = QPushButton()
        self.accept_button.clicked.connect(self.accept_action)
        actions.addWidget(self.accept_button)
        body.addWidget(self.confirmation)
        self.dismiss()

    def dismiss(self):
        self.pending = None
        self.confirmation.hide()

    def ask(self, title, details, callback):
        self.question.setText(details)
        self.accept_button.setText(title)
        self.pending = callback
        self.confirmation.show()
        QTimer.singleShot(0, lambda: self.scroll.ensureWidgetVisible(self.confirmation))

    def accept_action(self):
        action = self.pending
        self.dismiss()
        if action:
            action()


class PromptQueuePage(ToolPage):
    STATES = {"waiting": "Pendiente", "running": "En curso", "done": "Turno finalizado",
              "failed": "Requiere revisión", "cancelled": "Cancelado", "interrupted": "Interrumpido"}

    def __init__(self, owner):
        super().__init__(owner, "Cola de trabajos", "list-checks",
                         "Cada prompt de esta página se ejecuta en un chat nuevo. "
                         "La cola espera las aprobaciones del trabajo activo.")
        self.editor = QPlainTextEdit()
        self.editor.setPlaceholderText("Escribe un prompt. Para añadir varios a la vez, sepáralos con una línea que solo diga ===")
        self.editor.setMinimumHeight(125)
        self.folder = QLabel()
        self.folder.setTextFormat(Qt.TextFormat.PlainText)
        self.folder.setWordWrap(True)
        self.body.addWidget(self.folder)
        self.body.addWidget(self.editor)
        actions = QHBoxLayout()
        self.pause = QPushButton()
        self.pause.clicked.connect(lambda: owner._pause_prompt_queue(not owner.prompt_queue.paused))
        actions.addWidget(self.pause)
        actions.addStretch()
        self.add = QPushButton("Añadir a la cola")
        self.add.setObjectName("primaryAction")
        self.add.clicked.connect(self.enqueue)
        actions.addWidget(self.add)
        self.body.addLayout(actions)
        self.status = QLabel()
        self.body.addWidget(self.status)
        self.list = QListWidget()
        self.list.setMinimumHeight(155)
        self.list.currentItemChanged.connect(lambda *_: self.selection_changed())
        self.body.addWidget(self.list, 1)
        actions = QHBoxLayout()
        self.remove = QPushButton("Quitar pendiente")
        self.remove.clicked.connect(self.remove_selected)
        self.open = QPushButton("Abrir chat")
        self.open.clicked.connect(self.open_selected)
        actions.addWidget(self.remove)
        actions.addStretch()
        actions.addWidget(self.open)
        self.body.addLayout(actions)
        self.selection_changed()

    def enqueue(self):
        import re

        prompts = [part.strip() for part in re.split(r"(?m)^\s*===\s*$", self.editor.toPlainText())
                   if part.strip()]
        if prompts and self.owner._enqueue_prompts(prompts, separate=True):
            self.editor.clear()

    def activate(self):
        self.project = self.owner.files.working_root
        self.folder.setText(f"Carpeta inicial · {self.project}")
        self.refresh()

    def refresh(self):
        selected = self.selected_id()
        self.list.clear()
        queue = self.owner.prompt_queue
        self.pause.setText("Reanudar cola" if queue.paused else "Pausar cola")
        remaining = len(queue.waiting())
        self.status.setText(f"Pendientes · {remaining}" + (" · En pausa" if queue.paused else ""))
        for row, item in enumerate(queue.items):
            scope = "Chat nuevo" if item["separate"] else item["title"] or "Mismo chat"
            preview = " ".join(item["prompt"].split())
            label = f"{self.STATES[item['state']]} · {scope} · {preview[:95]}"
            entry = QListWidgetItem(label)
            entry.setData(Qt.ItemDataRole.UserRole, item["id"])
            if item["detail"]:
                entry.setToolTip(item["detail"])
            self.list.addItem(entry)
            if item["id"] == selected or (not selected and item is queue.active):
                self.list.setCurrentRow(row)
        self.selection_changed()

    def selected_id(self):
        item = self.list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def selected(self):
        key = self.selected_id()
        return next((item for item in self.owner.prompt_queue.items if item["id"] == key), None)

    def selection_changed(self):
        item = self.selected()
        self.remove.setEnabled(bool(item and item["state"] == "waiting"))
        self.open.setEnabled(bool(item and item.get("chat_id")))

    def remove_selected(self):
        if item := self.selected():
            self.owner._remove_queued_prompt(item["id"])

    def open_selected(self):
        if (item := self.selected()) and item.get("chat_id"):
            self.owner._load_chat(item["chat_id"])


class PluginsPage(ToolPage):
    def __init__(self, owner):
        super().__init__(owner, "Plugins", "blocks", "Local skills · Insert saved instructions into a draft before sending.")
        row = QHBoxLayout()
        self.count = QLabel()
        self.count.setObjectName("cardHeading")
        row.addWidget(self.count, 1)
        add = QPushButton(owner.glyph("plus"), "Import skill")
        add.clicked.connect(self.import_skill)
        row.addWidget(add)
        self.body.addLayout(row)
        self.list = QListWidget()
        self.list.currentTextChanged.connect(self.preview_skill)
        self.body.addWidget(self.list, 1)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setPlaceholderText("Import a SKILL.md or .txt file to get started. Skills stay on this computer.")
        self.body.addWidget(self.preview, 2)
        row = QHBoxLayout()
        self.remove = QPushButton("Remove")
        self.remove.clicked.connect(self.remove_skill)
        row.addWidget(self.remove)
        row.addStretch()
        self.insert = QPushButton("Insert into draft")
        self.insert.setObjectName("primaryAction")
        self.insert.clicked.connect(self.insert_skill)
        row.addWidget(self.insert)
        self.body.addLayout(row)

    @property
    def skills(self):
        return self.owner.workspace.state.setdefault("skills", {})

    def activate(self, selected=None):
        selected = selected or self.list.currentItem() and self.list.currentItem().text()
        names = sorted(self.skills, key=str.casefold)
        self.list.clear()
        self.list.addItems(names)
        self.list.setCurrentRow(names.index(selected) if selected in names else 0)
        self.count.setText(f"Installed locally · {len(names)}")
        self.preview_skill(self.list.currentItem().text() if names else "")

    def preview_skill(self, name):
        self.dismiss()
        self.preview.setPlainText(self.skills.get(name, ""))
        self.remove.setEnabled(bool(name))
        self.insert.setEnabled(bool(name))

    def insert_skill(self):
        content = self.skills[self.list.currentItem().text()]
        self.owner.show_chat()
        self.owner.composer.insertPlainText(content + "\n")

    def remove_skill(self):
        name = self.list.currentItem().text()
        def remove():
            self.skills.pop(name)
            self.owner.workspace.save()
            self.activate()
        self.ask("Remove", f"Remove {name} from local plugins? The source file will be kept.", remove)

    def import_skill(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import local instructions", "", "Skills (*.md *.txt)")
        if not path:
            return
        try:
            file = Path(path)
            if file.stat().st_size > 64000:
                raise ValueError("Maximum skill size is 64 KB.")
            name = (file.parent.name if file.stem.lower() == "skill" else file.stem) or file.stem
            content = file.read_text(encoding="utf-8-sig")
            if not content.strip():
                raise ValueError("This skill is empty.")
        except (OSError, ValueError) as exc:
            self.count.setText(str(exc))
            return
        def save():
            self.skills[name] = content
            self.owner.workspace.save()
            self.activate(name)
        if name in self.skills:
            self.ask("Replace", f"Replace {name}?", save)
        else:
            save()


class RepositoryPage(ToolPage):
    """Run Git only on user actions, without shell interpolation or the LLM."""
    def __init__(self, owner):
        super().__init__(owner, "Repository", "git-pull-request", "Manage your working folder and Git changes locally.")
        self.root = owner.files.working_root
        self.context = None
        self.refresh_later = False
        layout = self.body
        row = QHBoxLayout()
        layout.addLayout(row)
        self.location = QLineEdit(str(self.root))
        self.location.setReadOnly(True)
        row.addWidget(self.location)
        self.buttons = []
        self.button(row, "Open folder", self.browse)
        clone = QPushButton(owner.glyph("git-branch"), "Clone GitHub")
        clone.setCheckable(True)
        self.buttons.append(clone)
        row.addWidget(clone)
        form = QFrame()
        inputs = QHBoxLayout(form)
        inputs.setContentsMargins(0, 0, 0, 0)
        self.url = QLineEdit()
        self.url.setPlaceholderText("https://github.com/owner/repository")
        inputs.addWidget(self.url, 1)
        self.button(inputs, "Choose destination…", self.clone)
        form.hide()
        clone.toggled.connect(form.setVisible)
        layout.addWidget(form)
        self.status = QPlainTextEdit()
        self.status.setReadOnly(True)
        self.status.setMaximumBlockCount(500)
        self.status.setMinimumHeight(46)
        self.status.setMaximumHeight(92)
        layout.addWidget(self.status, 1)
        self.changes = QLabel("Changes")
        self.changes.setObjectName("cardHeading")
        layout.addWidget(self.changes)
        self.files = QListWidget()
        self.files.setMinimumHeight(90)
        layout.addWidget(self.files, 2)
        layout.addWidget(QLabel("Select files to stage. A commit includes all staged changes."))
        self.message = QLineEdit()
        self.message.setPlaceholderText("Commit message")
        self.message.textEdited.connect(self.dismiss)
        layout.addWidget(self.message)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.button(row, "Refresh", self.refresh)
        self.button(row, "Stage selected", self.stage)
        self.button(row, "Commit staged", self.commit)
        self.button(row, "Push", self.push)
        self.proc = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        env.insert("GIT_TERMINAL_PROMPT", "0")
        self.proc.setProcessEnvironment(env)
        self.proc.finished.connect(self.done)
        self.proc.errorOccurred.connect(self.error)

    def finish_read(self):
        if self.running() and self.operation in ("status", "branch", "diff"):
            self.refresh_later = False
            self.proc.waitForFinished(750)

    def running(self):
        return self.proc.state() != QProcess.ProcessState.NotRunning

    def activate(self):
        if self.running():
            self.refresh_later = True
            return
        self.refresh_later = False
        context = (self.owner.chat["id"], self.owner.files.working_root)
        if self.context != context:
            self.context = context
            self.root = context[1]
            self.location.setText(str(self.root))
            self.message.clear()
        self.refresh()

    def button(self, row, text, callback):
        b = QPushButton(text)
        if text == "Push":
            b.setObjectName("primaryAction")
        b.clicked.connect(callback)
        row.addWidget(b)
        self.buttons.append(b)

    def browse(self):
        value = QFileDialog.getExistingDirectory(self, "Repository", str(self.root))
        if value:
            self.root = Path(value)
            self.location.setText(value)
            self.message.clear()
            self.refresh()

    def clone(self):
        from GitHubClone import validate_github_url, GitHubCloneError
        url = self.url.text()
        try:
            validate_github_url(url.strip())
        except GitHubCloneError as error:
            self.status.setPlainText(str(error))
            return
        dest = QFileDialog.getExistingDirectory(self, "Clone into", str(self.root))
        if dest:
            self.owner.show_chat()
            draft = self.owner.composer.toPlainText()
            try:
                self.owner._start_clone_request(f'Clona {url.strip()} en "{dest}"')
            finally:
                self.owner.composer.setPlainText(draft)

    def run(self, args, callback=None):
        self.dismiss()
        git = shutil.which("git")
        if not git or not self.root.is_dir():
            self.status.setPlainText("Git or the selected folder is unavailable.")
            return
        self.operation = args[0]
        self.callback = callback
        for button in self.buttons:
            button.setEnabled(False)
        self.proc.setWorkingDirectory(str(self.root))
        self.proc.start(git, args)

    def error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.status.setPlainText(self.proc.errorString())
            for button in self.buttons:
                button.setEnabled(True)

    def done(self, code, status):
        for button in self.buttons:
            button.setEnabled(True)
        out = bytes(self.proc.readAllStandardOutput()).decode("utf8", "replace")
        err = bytes(self.proc.readAllStandardError()).decode("utf8", "replace")
        if self.refresh_later and self.isVisible() and self.context != (self.owner.chat["id"], self.owner.files.working_root):
            self.activate()
            return
        if code or status != QProcess.ExitStatus.NormalExit:
            self.status.setMaximumHeight(92)
            self.status.setPlainText((err or out or "Git failed")[-4000:])
        elif self.callback:
            self.callback(out)
        else:
            self.refresh((out or err or "Done")[-1000:])

    def refresh(self, summary=""):
        self.files.clear()
        self.changes.setText("Changes")
        self.status.setMaximumHeight(92)
        def show(raw):
            records = raw.rstrip("\0").split("\0")
            branch = records[0].removeprefix("## ")
            self.status.setPlainText((str(summary or "") + "\n" + branch).strip())
            self.status.setMaximumHeight(92 if summary else 48)
            self.changes.setText(f"Changes · {len(records)-1}" if len(records)>1 else "Working tree clean")
            for record in records[1:]:
                flags, name = record[:2], record[3:]
                state = {"??": "New", " M": "Modified", " D": "Deleted", "A ": "Staged · new",
                         "M ": "Staged", "D ": "Staged · deleted"}.get(flags, flags)
                item = QListWidgetItem(f"{name}    ·    {state}")
                item.setData(Qt.ItemDataRole.UserRole, record[3:])
                item.setCheckState(Qt.CheckState.Unchecked)
                self.files.addItem(item)
        self.run(["status", "--porcelain=v1", "-z", "-b", "--no-renames", "--untracked-files=all"], show)

    def stage(self):
        names = [self.files.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.files.count())
                 if self.files.item(i).checkState() == Qt.CheckState.Checked]
        if names:
            self.run(["add", "--", *[":(top,literal)" + name for name in names]])

    def commit(self):
        message = self.message.text().strip()
        if not message:
            self.message.setFocus()
            return
        def confirm(files):
            if not files.strip():
                self.status.setPlainText("No staged files.")
            else:
                self.status.setMaximumHeight(116)
                self.status.setPlainText(files)
                self.ask("Confirm commit", f"Commit all staged files in {self.root} with message “{message}”?",
                         lambda: self.run(["commit", "-m", message]))
        self.run(["diff", "--cached", "--name-status"], confirm)

    def push(self):
        def confirm(branch):
            branch = branch.strip()
            if not branch:
                self.status.setPlainText("Select a branch first.")
            else:
                self.ask("Confirm push", f"{self.root} · HEAD → origin/{branch}",
                         lambda: self.run(["push", "--set-upstream", "origin", f"HEAD:refs/heads/{branch}"]))
        self.run(["branch", "--show-current"], confirm)

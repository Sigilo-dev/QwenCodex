"""Local status indicators and non-blocking Git actions."""
import ctypes
import os
import shutil
from pathlib import Path
from PySide6.QtCore import QProcess, QProcessEnvironment, QTimer, Qt, QRectF, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QToolButton, QHBoxLayout, QVBoxLayout, QFrame, QDialog,
                               QLineEdit, QPlainTextEdit, QPushButton, QMessageBox,
                               QFileDialog, QLabel, QListWidget, QListWidgetItem)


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


class RepositoryDialog(QDialog):
    """Run Git only on user actions, without shell interpolation or the LLM."""
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.root = owner.files.working_root
        self.setWindowTitle("Repository")
        self.resize(620, 540)
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.location = QLineEdit(str(self.root))
        self.location.setReadOnly(True)
        row.addWidget(self.location)
        self.buttons = []
        self.button(row, "Open folder", self.browse)
        self.button(row, "Clone GitHub…", self.clone)
        self.status = QPlainTextEdit()
        self.status.setReadOnly(True)
        self.status.setMaximumBlockCount(500)
        layout.addWidget(self.status, 1)
        layout.addWidget(QLabel("Select files to stage. Commit includes all staged changes."))
        self.files = QListWidget()
        layout.addWidget(self.files, 2)
        self.message = QLineEdit()
        self.message.setPlaceholderText("Commit message")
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
        self.refresh()

    def button(self, row, text, callback):
        b = QPushButton(text)
        b.clicked.connect(callback)
        row.addWidget(b)
        self.buttons.append(b)

    def reject(self):
        if self.proc.state() == QProcess.ProcessState.NotRunning:
            super().reject()

    def browse(self):
        value = QFileDialog.getExistingDirectory(self, "Repository", str(self.root))
        if value:
            self.root = Path(value)
            self.location.setText(value)
            self.refresh()

    def clone(self):
        from PySide6.QtWidgets import QInputDialog
        from GitHubClone import validate_github_url, GitHubCloneError
        url, ok = QInputDialog.getText(self, "Clone repository", "GitHub HTTPS URL")
        if not ok:
            return
        try:
            validate_github_url(url.strip())
        except GitHubCloneError as error:
            self.status.setPlainText(str(error))
            return
        dest = QFileDialog.getExistingDirectory(self, "Clone into", str(self.root))
        if dest:
            self.accept()
            draft = self.owner.composer.toPlainText()
            try:
                self.owner._start_clone_request(f'Clona {url.strip()} en "{dest}"')
            finally:
                self.owner.composer.setPlainText(draft)

    def run(self, args, callback=None):
        git = shutil.which("git")
        if not git or not self.root.is_dir():
            self.status.setPlainText("Git or the selected folder is unavailable.")
            return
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
        if code or status != QProcess.ExitStatus.NormalExit:
            self.status.setPlainText((err or out or "Git failed")[-4000:])
        elif self.callback:
            self.callback(out)
        else:
            self.refresh((out or err or "Done")[-1000:])

    def refresh(self, summary=""):
        self.files.clear()
        def show(raw):
            records = raw.rstrip("\0").split("\0")
            self.status.setPlainText((str(summary or "") + "\n" + records[0]).strip())
            for record in records[1:]:
                item = QListWidgetItem(record)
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
            elif QMessageBox.question(self, "Commit staged files?", f"{message}\n\n{files[:1800]}") == QMessageBox.StandardButton.Yes:
                self.run(["commit", "-m", message])
        self.run(["diff", "--cached", "--name-status"], confirm)

    def push(self):
        def confirm(branch):
            branch = branch.strip()
            if not branch:
                self.status.setPlainText("Select a branch first.")
            elif QMessageBox.question(self, "Push to origin?", f"{self.root}\nHEAD → origin/{branch}",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
                self.run(["push", "--set-upstream", "origin", f"HEAD:refs/heads/{branch}"])
        self.run(["branch", "--show-current"], confirm)

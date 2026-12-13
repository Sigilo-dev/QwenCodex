"""In-window modal surfaces for the desktop workspace."""
from pathlib import Path
from shiboken6 import isValid

from PySide6.QtCore import QEvent, QEventLoop, QSize, Qt
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QFileDialog as QtPicker, QFrame, QHBoxLayout,
    QLabel, QLineEdit, QListWidget, QMessageBox as QtMessageBox, QPushButton,
    QScrollArea, QToolButton, QVBoxLayout, QWidget,
)


class Overlay(QFrame):
    def __init__(self, host, card):
        super().__init__(host)
        self.host = host
        self.card = card
        self.setObjectName("modalShade")
        self.scroll = QScrollArea(self)
        self.scroll.setObjectName("modalScroll")
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.viewport().setObjectName("modalViewport")
        self.scroll.setWidgetResizable(True)
        card.setParent(self.scroll.viewport(), Qt.WindowType.Widget)
        self.scroll.setWidget(card)
        card.ensurePolished()
        self.reposition()

    def reposition(self):
        self.setGeometry(self.host.rect())
        hint = self.card.minimumSizeHint().expandedTo(self.card.minimumSize())
        size = self.card.preferred.expandedTo(hint)
        width = min(self.width()-32, size.width())
        height = min(self.height()-32, size.height())
        self.scroll.setGeometry((self.width()-width)//2, (self.height()-height)//2, width, height)

    def mousePressEvent(self, event):
        if not self.scroll.geometry().contains(event.position().toPoint()):
            self.card.reject()
        event.accept()

    def eventFilter(self, obj, event):
        kind = event.type()
        if obj is self.host and kind == QEvent.Type.Resize:
            self.reposition()
        if self.host.active_overlay is not self:
            return False
        if obj is self.host and kind == QEvent.Type.Close:
            event.ignore()
            self.card.reject()
            return True
        if kind == QEvent.Type.Shortcut and obj.parent() is self.host:
            return True
        if kind == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape and not QApplication.activePopupWidget():
            self.card.reject()
            return True
        if kind == QEvent.Type.FocusIn and isinstance(obj, QWidget) and obj.window() is self.host and not self.isAncestorOf(obj):
            self.card.setFocus()
        return False


class FloatingDialog(QDialog):
    def __init__(self, title, icon, parent=None, size=None):
        super().__init__(parent, Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.owner = parent
        self.preferred = QSize(*(size or (540, 220)))
        self.setObjectName("floatingAppDialog")
        self.setWindowTitle(title)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.surface = QFrame()
        self.surface.setObjectName("floatingDialogSurface")
        outer.addWidget(self.surface)
        content = QVBoxLayout(self.surface)
        content.setContentsMargins(26, 23, 26, 26)
        content.setSpacing(16)
        header = QHBoxLayout()
        title_label = QLabel(title)
        title_label.setTextFormat(Qt.TextFormat.PlainText)
        title_label.setObjectName("floatingDialogTitle")
        header.addWidget(title_label, 1)
        close = QToolButton()
        close.setObjectName("floatingDialogCloseButton")
        close.setText("×")
        close.setToolTip("Close")
        close.setAccessibleName("Close")
        close.clicked.connect(self.reject)
        header.addWidget(close)
        content.addLayout(header)
        self.body_layout = QVBoxLayout()
        self.body_layout.setSpacing(12)
        content.addLayout(self.body_layout, 1)

    def exec(self):
        if self.owner is None:
            # Startup failures occur before the workspace exists.
            self.resize(self.preferred)
            return super().exec()
        host = self.owner.window()
        previous = getattr(host, "active_overlay", None)
        focus = QApplication.focusWidget()
        shade = Overlay(host, self)
        host.active_overlay = shade
        app = QApplication.instance()
        loop = QEventLoop()
        self.finished.connect(loop.quit)
        app.installEventFilter(shade)
        shade.show()
        shade.raise_()
        self.show()
        self.setFocus()
        self.focusNextChild()
        if hasattr(self, "initial_focus"):
            self.initial_focus.setFocus()
        try:
            loop.exec()
            return self.result()
        finally:
            app.removeEventFilter(shade)
            host.active_overlay = previous
            shade.hide()
            shade.deleteLater()
            if focus and isValid(focus) and focus.window() is host and focus.isVisible():
                focus.setFocus()

    def actions(self, text, callback, cancel=True):
        row = QHBoxLayout()
        row.addStretch()
        if cancel:
            button = QPushButton("Cancel")
            button.setObjectName("modalCancel")
            button.clicked.connect(self.reject)
            row.addWidget(button)
        action = QPushButton(text)
        action.setObjectName("modalPrimary")
        action.clicked.connect(callback)
        row.addWidget(action)
        self.body_layout.addLayout(row)
        return action


class MessageBox:
    StandardButton = QtMessageBox.StandardButton

    @staticmethod
    def _show(parent, title, text, question):
        card = FloatingDialog(title, "", parent, (580, 214))
        label = QLabel(text)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        label.setWordWrap(True)
        card.body_layout.addWidget(label, 1)
        card.actions("Confirm" if question else "OK", card.accept, question)
        return card.exec()

    @classmethod
    def question(cls, parent, title, text, *args, **kwargs):
        return cls.StandardButton.Yes if cls._show(parent, title, text, True) else cls.StandardButton.No

    @classmethod
    def information(cls, parent, title, text):
        cls._show(parent, title, text, False)
        return cls.StandardButton.Ok

    warning = information


class InputDialog:
    @staticmethod
    def getText(parent, title, label):
        card = FloatingDialog(title, "", parent)
        card.body_layout.addWidget(QLabel(label))
        field = card.initial_focus = QLineEdit()
        card.body_layout.addWidget(field)
        field.returnPressed.connect(card.accept)
        card.actions("Continue", card.accept)
        ok = card.exec()
        return field.text(), bool(ok)

    @staticmethod
    def getItem(parent, title, label, items, current=0, editable=False):
        card = FloatingDialog(title, "", parent)
        card.body_layout.addWidget(QLabel(label))
        field = card.initial_focus = QComboBox()
        field.addItems(items)
        field.setCurrentIndex(current)
        field.setEditable(editable)
        field.setMinimumWidth(150)
        field.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        card.body_layout.addWidget(field)
        card.actions("Open", card.accept)
        ok = card.exec()
        return field.currentText(), bool(ok)


class FileDialog:
    @staticmethod
    def _pick(parent, title, directory, mode, filters=""):
        card = FloatingDialog(title, "", parent, (810, 530))
        picker = QtPicker(card)
        picker.setOption(QtPicker.Option.DontUseNativeDialog, True)
        picker.setOption(QtPicker.Option.ReadOnly, True)
        picker.setWindowFlags(Qt.WindowType.Widget)
        picker.setSizeGripEnabled(False)
        picker.setFileMode(mode)
        for button in picker.findChildren(QToolButton):
            glyph = {"backButton": "chevron-left", "forwardButton": "chevron-right",
                     "toParentButton": "arrow-up"}.get(button.objectName())
            if glyph:
                button.setIcon(parent.window().glyph(glyph))
            elif button.objectName() in ("newFolderButton", "listModeButton", "detailModeButton"):
                button.hide()
        if directory:
            picker.setDirectory(str(directory))
        if filters:
            picker.setNameFilter(filters)
        if mode == QtPicker.FileMode.Directory:
            picker.setOption(QtPicker.Option.ShowDirsOnly, True)
        picker.accepted.connect(card.accept)
        picker.rejected.connect(card.reject)
        card.body_layout.addWidget(picker)
        return picker.selectedFiles() if card.exec() else []

    @classmethod
    def getExistingDirectory(cls, parent, title, directory=""):
        paths = cls._pick(parent, title, directory, QtPicker.FileMode.Directory)
        return paths[0] if paths else ""

    @classmethod
    def getOpenFileName(cls, parent, title, directory="", filters=""):
        paths = cls._pick(parent, title, directory, QtPicker.FileMode.ExistingFile, filters)
        return (paths[0] if paths else ""), filters

    @classmethod
    def getOpenFileNames(cls, parent, title):
        return cls._pick(parent, title, "", QtPicker.FileMode.ExistingFiles), ""


class CreateProject(FloatingDialog):
    def __init__(self, owner):
        super().__init__("Create project", "", owner, (678, 425))
        self.paths = []
        self.name = self.initial_focus = QLineEdit()
        self.name.setObjectName("projectName")
        self.name.setPlaceholderText("Project name")
        self.name.setMaxLength(100)
        self.name.setFixedHeight(52)
        self.name.setTextMargins(59, 0, 8, 0)
        self.name.returnPressed.connect(self.create)
        icon = QLabel(self.name)
        icon.setPixmap(owner.glyph("folder").pixmap(19, 19))
        icon.setGeometry(18, 15, 22, 22)
        divider = QFrame(self.name)
        divider.setObjectName("nameDivider")
        divider.setGeometry(51, 1, 1, 50)
        body = self.body_layout
        body.addWidget(self.name)
        label = QLabel("Source folders")
        label.setObjectName("sourceHeading")
        body.addWidget(label)
        box = QFrame()
        box.setObjectName("sourcePanel")
        panel = QVBoxLayout(box)
        panel.setContentsMargins(12, 10, 12, 10)
        panel.setSpacing(6)
        panel.addStretch()
        self.prompt = QPushButton(owner.glyph("chevron-down"), "Add a folder on this computer ")
        self.prompt.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.prompt.setObjectName("sourceHint")
        self.prompt.clicked.connect(self.add_folder)
        panel.addWidget(self.prompt, 0, Qt.AlignmentFlag.AlignHCenter)
        self.folders = QListWidget()
        self.folders.setMinimumHeight(50)
        self.folders.setMaximumHeight(66)
        self.folders.hide()
        panel.addWidget(self.folders)
        row = QHBoxLayout()
        row.addStretch()
        add = QPushButton(owner.glyph("folder-plus"), "Add")
        add.setObjectName("sourceAdd")
        add.clicked.connect(self.add_folder)
        row.addWidget(add)
        self.remove = QPushButton("Remove")
        self.remove.setObjectName("sourceAdd")
        self.remove.clicked.connect(self.remove_folder)
        self.remove.hide()
        row.addWidget(self.remove)
        row.addStretch()
        panel.addLayout(row)
        panel.addStretch()
        box.setMinimumHeight(135)
        body.addWidget(box, 1)
        self.error = QLabel()
        self.error.setObjectName("projectError")
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.error.setWordWrap(True)
        self.error.hide()
        body.addWidget(self.error)
        body.addSpacing(30)
        self.actions("Create project", self.create)

    def add_folder(self):
        path = FileDialog.getExistingDirectory(self, "Add source folder", self.owner.workspace.projects_dir)
        if not path:
            return
        folder = Path(path).resolve()
        if folder not in self.paths:
            self.paths.append(folder)
            self.folders.addItem(str(folder))
            self.folders.setCurrentRow(len(self.paths)-1)
            if not self.name.text().strip():
                self.name.setText(folder.name)
            self.prompt.hide()
            self.folders.show()
            self.remove.show()

    def remove_folder(self):
        index = self.folders.currentRow()
        if index >= 0:
            self.paths.pop(index)
            self.folders.takeItem(index)
        self.prompt.setVisible(not self.paths)
        self.folders.setVisible(bool(self.paths))
        self.remove.setVisible(bool(self.paths))

    def create(self):
        name = self.name.text().strip()
        store = self.owner.workspace
        try:
            if not name or name.endswith(".") or any(c in name for c in '<>:"/\\|?*') or Path(name).is_reserved():
                raise ValueError("Enter a valid project name.")
            projects = store.state.get("project_sources", {})
            if any(n.casefold() == name.casefold() for n in projects):
                raise ValueError("This project name is already in use.")
            if not self.paths:
                path = store.projects_dir / name
                path.mkdir()
                self.paths.append(path)
            for folder in self.paths:
                if not folder.is_dir():
                    raise ValueError(f"Folder unavailable · {folder}")
            store.state["project_sources"] = {**projects, name: list(map(str, self.paths))}
            try:
                store.save()
            except OSError:
                store.state["project_sources"] = projects
                raise
        except (ValueError, OSError) as exc:
            self.error.setText(str(exc))
            self.error.show()
            self.name.setFocus()
            return
        self.accept()

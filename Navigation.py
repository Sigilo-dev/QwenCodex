"""Chat navigation, local instruction plugins and message actions."""
from pathlib import Path
from Overlays import InputDialog, MessageBox as QMessageBox, FileDialog as QFileDialog
import copy

from PySide6.QtGui import QColor, QFont
from PySide6.QtCore import Qt, QSize, QTimer, QPoint
from PySide6.QtWidgets import (QApplication, QLineEdit, QMenu, QHBoxLayout,
                               QListWidgetItem, QToolButton, QFrame, QStyledItemDelegate, QStyle,
                               QStyleOptionViewItem, QLabel, QListWidget, QPushButton)
from LocalControls import Monitor, RepositoryPage, PluginsPage

ROLE = Qt.ItemDataRole.UserRole


class SidebarList(QListWidget):
    release_x = None

    def mouseReleaseEvent(self, event):
        self.release_x = event.position().x()
        try:
            super().mouseReleaseEvent(event)
        finally:
            self.release_x = None


class ChatDelegate(QStyledItemDelegate):
    def __init__(self, parent, icon):
        super().__init__(parent)
        self.icon = icon

    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        kind = index.data(ROLE + 1)
        hover = bool(opt.state & QStyle.StateFlag.State_MouseOver)
        rect = opt.rect.adjusted(1, 1, -1, -1)
        palette = opt.palette
        painter.save()
        painter.setRenderHint(painter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        selected = bool(index.data(ROLE + 3)) and not self.parent().property("toolActive")
        dark = palette.color(palette.ColorRole.Text).lightness() > 128
        if kind in ("chat", "project") and (hover or selected):
            painter.setBrush(QColor(("#282828" if selected else "#242424") if dark else
                                    ("#dedede" if selected else "#e8e8e8")))
            painter.drawRoundedRect(rect, 11, 11)
        font = opt.font
        if kind == "section":
            font.setBold(True)
        elif selected:
            font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        ink = palette.color(palette.ColorRole.Text)
        if dark:
            ink = QColor("#fafafa" if selected else "#888888" if kind == "section"
                         else "#555555" if kind == "empty" else "#cecece")
        painter.setPen(ink)
        label = rect.adjusted(11, 0, -10, 0)
        if kind == "section" and hover:
            x = label.left() + painter.fontMetrics().horizontalAdvance(opt.text) + 5
            painter.setOpacity(.75)
            self.icon("chevron-right" if index.data(ROLE+2) else "chevron-down").paint(
                painter, x, rect.center().y()-8, 16, 16)
            if opt.text in ("Projects", "Recents"):
                self.icon("plus").paint(painter, rect.right()-32, rect.center().y()-9, 18, 18)
            painter.setOpacity(1)
        elif kind == "project":
            self.icon("folder").paint(painter, label.left(), rect.center().y()-9, 18, 18)
            label.adjust(29, 0, 0, 0)
        elif hover and kind == "chat":
            pin, archived = index.data(ROLE+2)
            for i, glyph in enumerate(("archive-restore" if archived else "archive", "pin-off" if pin else "pin")):
                self.icon(glyph).paint(painter, rect.right()-26-32*i, rect.center().y()-8, 16, 16)
            label.adjust(0, 0, -64, 0)
        painter.drawText(label, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                         painter.fontMetrics().elidedText(opt.text, Qt.TextElideMode.ElideRight, label.width()))
        painter.restore()


class Navigation:
    def build_navigation(self, nav, icon):
        self.glyph = icon
        self.archive_mode = False
        self.folded = set(self.workspace.state.get("collapsed_sections", []))
        row = QHBoxLayout()
        brand = QLabel("Qwen Codex")
        brand.setObjectName("brand")
        row.addWidget(brand)
        row.addStretch()
        row.addWidget(self._icon_button("list-filter", "Filter chats", self.filter_menu))
        row.addWidget(self._icon_button("search", "Search chats", self.toggle_search))
        nav.addLayout(row)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search chats")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._refresh_navigation)
        self.search.hide()
        nav.addWidget(self.search)
        self.new_chat_button = self._sidebar_action("square-pen", "New Chat", "New Chat (Ctrl+N)", self.new_chat)
        self.repo_button = self._sidebar_action("git-pull-request", "Repository", "Clone, commit and push", self.repository)
        self.plugins_button = self._sidebar_action("blocks", "Plugins", "Local skills", self.plugins)
        self.repo_button.setCheckable(True)
        self.plugins_button.setCheckable(True)
        for button in (self.new_chat_button, self.repo_button, self.plugins_button):
            button.setIconSize(QSize(20,20))
            nav.addWidget(button)
        for name, glyph, label, fn in (
                ("queue", "list-checks", "Queue analysis", self._queue_analysis),
                ("versions", "history", "Versions", self.show_versions),
                ("tasks", "list-checks", "Plan by blocks", self.show_task),
                ("settings", "sliders-horizontal", "Context settings", self.open_context_settings)):
            b = self._sidebar_action(glyph, label, label, fn)
            b.setParent(self.sidebar)
            b.hide()
            setattr(self, name + "_button", b)
        self.chats_list = SidebarList()
        self.chats_list.setMouseTracking(True)
        self.chats_list.setItemDelegate(ChatDelegate(self.chats_list, icon))
        self.chats_list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.chats_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.chats_list.itemClicked.connect(self.activate_row)
        self.chats_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.chats_list.customContextMenuRequested.connect(self._chat_context_menu)
        nav.addWidget(self.chats_list, 1)
        self.monitor = Monitor(self, icon)
        nav.addWidget(self.monitor)

    def toggle_search(self):
        if self.search.isHidden():
            self.search.show()
            self.search.setFocus()
        else:
            self.search.clear()
            self.search.hide()

    def filter_menu(self):
        menu = QMenu(self)
        for name, value in (("Chats", False), ("Archived", True)):
            action = menu.addAction(name)
            action.setCheckable(True)
            action.setChecked(value == self.archive_mode)
            action.triggered.connect(lambda _, v=value: self.show_archive(v))
        menu.exec(self.sender().mapToGlobal(QPoint(0, 34)))

    def show_archive(self, enabled):
        self.archive_mode = enabled
        self._refresh_navigation()

    def _refresh_navigation(self):
        view = self.chats_list
        offset = view.verticalScrollBar().value()
        view.clear()
        query = self.search.text().casefold().strip()
        def row(name, kind, key=None, extra=None):
            item = QListWidgetItem(name)
            item.setSizeHint(QSize(1, 49 if kind == "section" else 40))
            item.setData(ROLE, key)
            item.setData(ROLE+1, kind)
            item.setData(ROLE+2, extra)
            if kind in ("project", "chat"):
                item.setToolTip(name)
            item.setData(ROLE+3, (kind == "chat" and key == self.chat["id"]) or
                         (kind == "project" and key == self.chat.get("project") and not self.chat.get("messages")))
            view.addItem(item)
            if kind == "chat" and key == self.chat["id"]:
                view.setCurrentItem(item)
        chats = [c for c in self.workspace.chats() if query in c["title"].casefold()
                 and bool(c["archived"]) == self.archive_mode]
        for name in (["Archived"] if self.archive_mode else ["Pinned", "Projects", "Recents"]):
            folded = name in self.folded and not query
            row(name, "section", name, folded)
            if folded:
                continue
            before = view.count()
            if name == "Projects":
                grouped = set()
                for title, folders in self.workspace.state.get("project_sources", {}).items():
                    if not folders:
                        continue
                    grouped.update(folders)
                    if query in title.casefold() or any(query in folder.casefold() for folder in folders):
                        current = self.chat.get("project")
                        row(title, "project", current if current in folders else folders[0], folders)
                for p in self.workspace.state.get("projects", []):
                    if p in grouped:
                        continue
                    if query in p.casefold():
                        row(Path(p).name or p, "project", p)
            else:
                for c in chats:
                    if self.archive_mode or bool(c["pinned"]) == (name == "Pinned"):
                        row(c["title"] or "New Chat", "chat", c["id"], [bool(c["pinned"]), self.archive_mode])
            if view.count() == before:
                row({"Projects":"No projects", "Pinned":"No pinned chats"}.get(name, "No chats"), "empty")
        view.verticalScrollBar().setValue(offset)

    def activate_row(self, item):
        view = self.chats_list
        key, kind = item.data(ROLE), item.data(ROLE+1)
        distance = view.visualItemRect(item).right() - view.release_x if view.release_x is not None else -1
        if kind == "section":
            if 0 <= distance < 44 and key in ("Projects", "Recents"):
                if key == "Projects":
                    self.new_project()
                else:
                    self.new_chat()
                return
            self.folded.symmetric_difference_update({key})
            self.workspace.state["collapsed_sections"] = sorted(self.folded)
            self.workspace.save()
            self._refresh_navigation()
        elif kind == "project":
            if self._busy():
                return
            folders = item.data(ROLE+2) or []
            if len(folders) > 1:
                key, ok = InputDialog.getItem(self, item.text(), "Source folder", folders, folders.index(key))
                if not ok:
                    return
            if not Path(key).is_dir():
                QMessageBox.warning(self, "Project", f"Folder not found: {key}")
                return
            self.choose_folder(key)
        elif kind == "chat":
            if 0 <= distance < 64:
                self.flag_chat(key, "archived" if distance < 32 else "pinned")
            else:
                self._load_chat(key)

    def flag_chat(self, key, flag):
        if self._busy() or self.background.contains(key):
            return
        chat = self.chat if key == self.chat["id"] else self.workspace.load_chat(key)
        chat[flag] = not chat.get(flag, False)
        if chat[flag]:
            chat["pinned" if flag == "archived" else "archived"] = False
        self.workspace.save_chat(chat, activate=False, touch=False)
        self._navigation_cache[key] = copy.deepcopy(chat)
        if chat.get("archived") and key == self.chat["id"]:
            self.new_chat()
            self.workspace.state.pop("last_chat", None)
            self.workspace.save()
        self._refresh_navigation()

    def _chat_context_menu(self, pos):
        item = self.chats_list.itemAt(pos)
        if item and item.data(ROLE+1) == "chat":
            self.chat_menu(item.data(ROLE), self.chats_list.viewport().mapToGlobal(pos))

    def chat_menu(self, key, pos):
        if self._busy():
            return
        current = key == self.chat["id"]
        if current:
            self._save_chat()
        chat = self.workspace.load_chat(key)
        if not chat:
            return
        menu = QMenu(self)
        if self.background.contains(key):
            menu.addAction("Cancel analysis", lambda: self.background.cancel(key))
        else:
            menu.addAction(self.glyph("square-pen"), "Rename", lambda: self._rename_chat(key, chat["title"]))
            pinned = chat.get("pinned")
            menu.addAction(self.glyph("pin-off" if pinned else "pin"), "Unpin" if pinned else "Pin",
                           lambda: self.flag_chat(key, "pinned"))
            menu.addAction(self.glyph("copy"), "Copy chat", lambda: QApplication.clipboard().setText(
                "\n\n".join(m["content"] for m in chat["messages"])))
            if not current and chat.get("job_status") == "Ready":
                menu.addAction("Import result into current chat", lambda: self._import_result(key))
            menu.addSeparator()
            menu.addAction(self.glyph("archive"), "Unarchive" if chat.get("archived") else "Archive",
                           lambda: self.flag_chat(key, "archived"))
            menu.addAction(self.glyph("trash-2", "#ff736b"), "Permanently delete", lambda: self._delete_chat(key))
        menu.exec(pos)
        menu.deleteLater()

    def show_chat(self, remember=False):
        if not self.pages.currentIndex():
            return
        self.forward_page = self.pages.currentWidget() if remember else None
        self.pages.setCurrentIndex(0)
        self.sync_page()
        self.composer.setFocus()

    def sync_page(self):
        current = self.pages.currentWidget()
        self.repo_button.setChecked(current is self.repo_page)
        self.plugins_button.setChecked(current is self.plugins_page)
        self.chats_list.setProperty("toolActive", bool(self.pages.currentIndex()))
        self.chats_list.viewport().update()
        self._update_navigation_actions()

    def show_page(self, page):
        if self.pages.currentWidget() is page:
            self.show_chat(remember=True)
            return
        self.forward_page = None
        if self.pages.indexOf(page) < 0:
            self.pages.addWidget(page)
        self.pages.setCurrentWidget(page)
        page.activate()
        self.sync_page()

    def repository(self):
        if not self._busy():
            if self.repo_page is None:
                self.repo_page = RepositoryPage(self)
            self.show_page(self.repo_page)

    def plugins(self):
        if not self._busy():
            if self.plugins_page is None:
                self.plugins_page = PluginsPage(self)
            self.show_page(self.plugins_page)

    def pick_files(self):
        self.show_chat()
        paths, _ = QFileDialog.getOpenFileNames(self, "Attach files")
        if paths:
            self.composer.insertPlainText("\n" + "\n".join(chr(96) + p + chr(96) for p in paths))

    def attach_files(self):
        menu = QMenu(self)
        menu.setMinimumWidth(self.composer_column.width())
        menu.addSection("Add")
        menu.addAction(self.glyph("paperclip"), "Files…\tCtrl+U", self.pick_files)
        menu.addAction(self.glyph("folder"), "Working folder…", self.choose_folder)
        menu.addAction(self.glyph("list-checks"), self.queue_button.text(), self._queue_analysis)
        menu.addAction(self.glyph("blocks"), "Plugins", self.plugins)
        menu.addSeparator()
        menu.addAction(self.glyph("history"), "Versions", self.show_versions)
        menu.addAction(self.glyph("list-checks"), "Plan by blocks", self.show_task)
        menu.addAction(self.glyph("sliders-horizontal"), "Context settings", self.open_context_settings)
        menu.exec(self.composer_column.mapToGlobal(QPoint(0, -menu.sizeHint().height()-6)))
        menu.deleteLater()

    def message_menu(self, message, pos):
        menu = QMenu(self)
        if message.timestamp:
            menu.addSection(message.timestamp.replace("T", " ")[:19])
        menu.addAction(self.glyph("copy"), "Copy", lambda: QApplication.clipboard().setText(message.text))
        menu.addAction(self.glyph("volume-2"), "Read aloud", lambda: self.speak(message.text))
        menu.addAction(self.glyph("trash-2"), "Delete message", lambda: self.delete_message(message)).setEnabled(not self._busy())
        menu.exec(pos)
        menu.deleteLater()

    def speak(self, text):
        from PySide6.QtTextToSpeech import QTextToSpeech
        if not hasattr(self, "speaker"):
            self.speaker = QTextToSpeech(self)
        if self.speaker.state() == QTextToSpeech.State.Speaking:
            self.speaker.stop()
        else:
            self.speaker.say(text)

    def delete_message(self, message):
        if self._busy() or QMessageBox.question(self, "Delete message?", "Remove this message from the chat? Files will not change.") != QMessageBox.StandardButton.Yes:
            return
        row = message.parentWidget()
        self.message_layout.removeWidget(row)
        row.deleteLater()
        if self.current_message is message:
            self.current_message = None
        self._save_chat()
        self.conversation = list(self.chat["messages"])
        if not self.conversation:
            self.workspace.save_chat(self.chat)
            self.empty_state.show()
            self._refresh_navigation()

    def recording(self, active):
        self.voice_active = active
        self.voice.setVisible(active)
        self.composer.setVisible(not active)
        self.tool_row.setVisible(not active)
        self.chats_list.setEnabled(not active)
        self.new_chat_button.setEnabled(not active)
        if not active:
            self.composer.setFocus()

    def transcript(self, text, send):
        self.composer.insertPlainText((" " if self.composer.toPlainText() else "") + text)
        if send:
            self.send_prompt()

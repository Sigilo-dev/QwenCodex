"""Chat navigation, local instruction plugins and message actions."""
from pathlib import Path
from Overlays import InputDialog, MessageBox as QMessageBox, FileDialog as QFileDialog
import copy

from PySide6.QtGui import QColor, QFont, QDrag, QPainter, QPen, QPixmap, QDesktopServices
from PySide6.QtCore import Qt, QSize, QTimer, QPoint, QMimeData, QUrl, Signal
from PySide6.QtWidgets import (QApplication, QLineEdit, QMenu, QHBoxLayout,
                               QListWidgetItem, QToolButton, QFrame, QStyledItemDelegate, QStyle,
                               QStyleOptionViewItem, QLabel, QListWidget, QPushButton)
from LocalControls import Monitor, RepositoryPage, PluginsPage

ROLE = Qt.ItemDataRole.UserRole


class SidebarList(QListWidget):
    moved = Signal(str, str)
    mime = "application/x-qwencodex-chat"
    target = None
    origin = None

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)

    def mousePressEvent(self, event):
        self.origin = None
        item = self.itemAt(event.position().toPoint())
        if event.button() == Qt.MouseButton.LeftButton and item and item.data(ROLE+1) == "chat":
            self.origin = (event.position().toPoint(), item.data(ROLE), item.text())
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.origin and event.buttons() & Qt.MouseButton.LeftButton:
            start, key, title = self.origin
            if (event.position().toPoint() - start).manhattanLength() >= QApplication.startDragDistance():
                self.origin = None
                drag = QDrag(self)
                data = QMimeData()
                data.setData(self.mime, key.encode("ascii"))
                drag.setMimeData(data)
                badge = QPixmap(min(420, self.fontMetrics().horizontalAdvance(title)+46), 38)
                badge.fill(Qt.GlobalColor.transparent)
                painter = QPainter(badge)
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.setBrush(QColor("#171717"))
                painter.setPen(QColor("#393939"))
                painter.drawRoundedRect(badge.rect().adjusted(1,1,-1,-1), 12, 12)
                painter.setFont(self.font())
                painter.setPen(QColor("#ededed"))
                painter.drawText(badge.rect().adjusted(15,0,-12,0), Qt.AlignmentFlag.AlignVCenter,
                                 self.fontMetrics().elidedText(title, Qt.TextElideMode.ElideRight, badge.width()-30))
                painter.end()
                drag.setPixmap(badge)
                drag.setHotSpot(QPoint(12,19))
                drag.exec(Qt.DropAction.MoveAction)
                self.target = None
                self.viewport().update()
                drag.deleteLater()
                return
        super().mouseMoveEvent(event)

    def dragEnterEvent(self, event):
        if event.source() is self and event.mimeData().hasFormat(self.mime):
            event.setDropAction(Qt.DropAction.MoveAction)
            event.accept()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        pos = event.position().toPoint()
        bar = self.verticalScrollBar()
        if pos.y() < 24 or pos.y() > self.viewport().height()-24:
            bar.setValue(bar.value() + (-20 if pos.y() < 24 else 20))
        item = self.itemAt(pos)
        self.target = item.data(ROLE+4) if item and event.source() is self else None
        self.viewport().update()
        if self.target:
            event.setDropAction(Qt.DropAction.MoveAction)
            event.accept()
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self.target = None
        self.viewport().update()
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        item = self.itemAt(event.position().toPoint())
        if (event.source() is not self or not event.mimeData().hasFormat(self.mime)
                or not item or not item.data(ROLE+4)):
            event.ignore()
            return
        key = bytes(event.mimeData().data(self.mime)).decode("ascii")
        target = item.data(ROLE+4)
        self.target = None
        event.setDropAction(Qt.DropAction.MoveAction)
        event.accept()
        self.moved.emit(key, target)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.target:
            rows = [self.visualItemRect(self.item(i)) for i in range(self.count())
                    if self.item(i).data(ROLE+4) == self.target]
            if rows:
                painter = QPainter(self.viewport())
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.setPen(QPen(QColor("#169cff"), 2))
                painter.setBrush(QColor(20, 145, 245, 22))
                painter.drawRoundedRect(rows[0].united(rows[-1]).adjusted(2,1,-2,-1), 11, 11)
                painter.end()

    release_x = None

    def mouseReleaseEvent(self, event):
        self.origin = None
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
            self.icon("folder-open" if index.data(ROLE+5) else "folder").paint(
                painter, label.left(), rect.center().y()-9, 18, 18)
            if hover:
                self.icon("square-pen").paint(painter, rect.right()-27, rect.center().y()-8, 16, 16)
                label.adjust(0, 0, -32, 0)
            label.adjust(29, 0, 0, 0)
        elif hover and kind == "chat":
            pin, archived = index.data(ROLE+2)
            for i, glyph in enumerate(("archive-restore" if archived else "archive", "pin-off" if pin else "pin")):
                self.icon(glyph).paint(painter, rect.right()-26-32*i, rect.center().y()-8, 16, 16)
            label.adjust(0, 0, -64, 0)
        if kind == "chat" and index.data(ROLE+4):
            label.adjust(29, 0, 0, 0)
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
        self.prompt_queue_button = self._sidebar_action("list-checks", "Q", "Cola de trabajos", self.show_prompt_queue)
        self.prompt_queue_button.setCheckable(True)
        for button in (self.new_chat_button, self.repo_button, self.plugins_button, self.prompt_queue_button):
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
        self.chats_list.moved.connect(self.move_chat)
        self.open_projects = set(self.workspace.state.get("expanded_projects", []))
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
        def row(name, kind, key=None, extra=None, project=None, expanded=False):
            item = QListWidgetItem(name)
            item.setSizeHint(QSize(1, 49 if kind == "section" else 40))
            item.setData(ROLE, key)
            item.setData(ROLE+1, kind)
            item.setData(ROLE+2, extra)
            item.setData(ROLE+4, project)
            item.setData(ROLE+5, expanded)
            if kind in ("project", "chat"):
                item.setToolTip(name)
            item.setData(ROLE+3, (kind == "chat" and key == self.chat["id"]) or
                         (kind == "project" and key == self.chat.get("project") and not self.chat.get("messages")))
            view.addItem(item)
            if kind == "chat" and key == self.chat["id"]:
                view.setCurrentItem(item)
        chats = [c for c in self.workspace.chats() if bool(c["archived"]) == self.archive_mode]
        projects = self.project_groups()
        members = {key: [] for key in projects}
        recent = []
        for c in chats:
            group = self.project_for(c, projects)
            if group:
                members[group].append(c)
            elif not c["pinned"]:
                recent.append(c)

        def chat_row(chat, group=None):
            row(chat["title"] or "New Chat", "chat", chat["id"], [bool(chat["pinned"]), self.archive_mode], group)

        for name in (["Archived"] if self.archive_mode else ["Pinned", "Projects", "Recents"]):
            folded = name in self.folded and not query
            row(name, "section", name, folded)
            if folded:
                continue
            before = view.count()
            if name == "Projects":
                for key, (title, folders) in projects.items():
                    matches = query in title.casefold() or any(query in folder.casefold() for folder in folders)
                    children = [c for c in members[key] if matches or query in c["title"].casefold()]
                    if not matches and not children:
                        continue
                    expanded = bool(query) or key in self.open_projects
                    row(title, "project", key, folders, key, expanded)
                    if expanded:
                        for c in children:
                            chat_row(c, key)
                        if not children:
                            row("No chats", "empty", project=key)
            else:
                listing = chats if self.archive_mode else recent if name == "Recents" else [c for c in chats if c["pinned"]]
                for c in listing:
                    if query in c["title"].casefold():
                        chat_row(c)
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
            if 0 <= distance < 36:
                self.project_chat(key)
                return
            self.open_projects.symmetric_difference_update({key})
            self.save_expansion()
            self._refresh_navigation()
        elif kind == "chat":
            if 0 <= distance < 64:
                self.flag_chat(key, "archived" if distance < 32 else "pinned")
            else:
                self._load_chat(key)

    def project_groups(self):
        state = self.workspace.state
        aliases = state.get("project_aliases", {})
        hidden = set(state.get("hidden_projects", []))
        groups = {}
        sources = set()
        for title, folders in state.get("project_sources", {}).items():
            if folders:
                sources.update(folders)
                groups[folders[0]] = (aliases.get(folders[0], title), folders)
        for path in state.get("projects", []):
            if not any(Path(path).is_relative_to(folder) for folder in sources):
                groups[path] = (aliases.get(path, Path(path).name or path), [path])
        pins = state.get("pinned_projects", [])
        return {k: groups[k] for k in sorted(groups, key=lambda key: key not in pins) if k not in hidden}

    @staticmethod
    def project_for(chat, groups):
        if not chat.get("project") or chat.get("outside_project"):
            return None
        path = Path(chat["project"])
        matches = [(len(Path(folder).parts), key) for key, (_, folders) in groups.items()
                   for folder in folders if path.is_relative_to(folder)]
        return max(matches)[1] if matches else None

    def save_expansion(self):
        self.workspace.state["expanded_projects"] = sorted(self.open_projects)
        self.workspace.state["collapsed_sections"] = sorted(self.folded)
        self.workspace.save()

    def project_chat(self, key):
        group = self.project_groups().get(key)
        if not group or self._busy():
            return
        self.open_projects.add(key)
        self.save_expansion()
        folders = group[1]
        folder = key
        if len(folders) > 1:
            folder, ok = InputDialog.getItem(self, group[0], "Source folder", folders, 0)
            if not ok:
                return
        if Path(folder).is_dir():
            self.choose_folder(folder)
        else:
            QMessageBox.warning(self, "Project", f"Folder not found: {folder}")

    def move_chat(self, key, target):
        if self._busy() or self.background.contains(key):
            return
        groups = self.project_groups()
        if target and target not in groups:
            return
        current = key == self.chat["id"]
        if current:
            self._save_chat()
        chat = self.workspace.load_chat(key)
        if not chat:
            return
        if target:
            if not Path(target).is_dir():
                QMessageBox.warning(self, "Project", f"Folder not found: {target}")
                return
            if self.project_for(chat, groups) != target:
                chat["project"] = target
            chat.pop("outside_project", None)
            self.open_projects.add(target)
            self.folded.discard("Projects")
        else:
            chat["outside_project"] = True
        self.workspace.save_chat(chat, activate=False, touch=False)
        self._navigation_cache[key] = copy.deepcopy(chat)
        self.save_expansion()
        if current:
            self.chat.update(chat)
            self._release_task_access()
            self.files.working_root = Path(chat["project"] or self.workspace.projects_dir)
            self.files.authorized_roots = [self.workspace.projects_dir]
            self.project_granted = self.files.working_root.is_relative_to(self.workspace.projects_dir)
            self._show_working_folder()
        self._refresh_navigation()

    def project_menu(self, key, pos):
        if self._busy():
            return
        title, _ = self.project_groups()[key]
        state = self.workspace.state
        pinned = state.setdefault("pinned_projects", [])
        menu = QMenu(self)
        pin = menu.addAction(self.glyph("pin-off" if key in pinned else "pin"), "Unpin" if key in pinned else "Pin")
        edit = menu.addAction(self.glyph("square-pen"), "Edit")
        create = menu.addAction(self.glyph("plus"), "New chat")
        menu.addSeparator()
        explore = menu.addAction(self.glyph("folder"), "Open in Explorer")
        archive = menu.addAction(self.glyph("archive"), "Archive chats")
        menu.addSeparator()
        remove = menu.addAction(self.glyph("x"), "Remove project")
        selected = menu.exec(pos)
        menu.deleteLater()
        if selected == pin:
            if key in pinned:
                pinned.remove(key)
            else:
                pinned.append(key)
        elif selected == edit:
            value, ok = InputDialog.getText(self, "Edit project", "Project name")
            if ok and value.strip():
                state.setdefault("project_aliases", {})[key] = value.strip()
        elif selected == create:
            self.project_chat(key)
            return
        elif selected == explore:
            QDesktopServices.openUrl(QUrl.fromLocalFile(key))
            return
        elif selected == archive:
            groups = self.project_groups()
            keys = [c["id"] for c in self.workspace.chats() if not c["archived"] and self.project_for(c, groups) == key]
            if keys and QMessageBox.question(self, "Archive chats", f"Archive {len(keys)} chats in {title}?") == QMessageBox.StandardButton.Yes:
                for chat_id in keys:
                    self.flag_chat(chat_id, "archived")
        elif selected == remove:
            if QMessageBox.question(self, "Remove project", "Remove this project from the sidebar? Chats and files will be kept.") == QMessageBox.StandardButton.Yes:
                state.setdefault("hidden_projects", []).append(key)
                self.open_projects.discard(key)
        else:
            return
        self.save_expansion()
        self._refresh_navigation()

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

        elif item and item.data(ROLE+1) == "project":
            self.project_menu(item.data(ROLE), self.chats_list.viewport().mapToGlobal(pos))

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
            groups = self.project_groups()
            if groups and not chat.get("archived"):
                move = menu.addMenu(self.glyph("folder"), "Move to project")
                active = self.project_for(chat, groups)
                for project, (title, folders) in groups.items():
                    action = move.addAction(self.glyph("folder"), title)
                    action.setToolTip(project)
                    action.setEnabled(project != active)
                    action.triggered.connect(lambda _, p=project: self.move_chat(key, p))
                if active:
                    move.addSeparator()
                    move.addAction("Remove from project", lambda: self.move_chat(key, ""))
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
        self.prompt_queue_button.setChecked(current is self.prompt_queue_page)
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

    def _compose_web_request(self, command):
        if self._busy():
            return
        draft = self.composer.toPlainText()
        if not draft.lstrip().startswith(command + " "):
            self.composer.setPlainText(command + " " + draft.lstrip())
        cursor = self.composer.textCursor()
        cursor.setPosition(len(self.composer.toPlainText()))
        self.composer.setTextCursor(cursor)
        self.composer.setFocus()

    def attach_files(self):
        menu = QMenu(self)
        menu.setMinimumWidth(self.composer_column.width())
        menu.addSection("Add")
        menu.addAction(self.glyph("paperclip"), "Files…\tCtrl+U", self.pick_files)
        menu.addAction(self.glyph("folder"), "Working folder…", self.choose_folder)
        menu.addAction(self.glyph("search"), "Buscar en la web…",
                       lambda: self._compose_web_request("/web")).setEnabled(not self._busy())
        menu.addAction(self.glyph("link"), "Leer página web…",
                       lambda: self._compose_web_request("/leer")).setEnabled(not self._busy())
        menu.addAction(self.glyph("list-checks"), self.queue_button.text(), self._queue_analysis)
        orchestration = menu.addAction(self.glyph("list-checks"), "Orchestration")
        orchestration.setCheckable(True)
        orchestration.setChecked(not self.orchestration.isHidden())
        orchestration.setEnabled(not self._busy())
        orchestration.toggled.connect(self.orchestration.setVisible)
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

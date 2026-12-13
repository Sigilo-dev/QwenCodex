from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import QApplication
from Overlays import MessageBox as QMessageBox

import ChatWindow as ui
from Workspace import MODEL, Workspace

_APP = None


def app_instance():
    global _APP
    if _APP is None:
        _APP = QApplication.instance() or QApplication([])
    return _APP


def test_composer_enter_sends_and_control_enter_adds_a_line():
    app_instance()
    composer = ui.Composer()
    composer.setPlainText("first line")
    cursor = composer.textCursor()
    cursor.movePosition(cursor.MoveOperation.End)
    composer.setTextCursor(cursor)
    spy = QSignalSpy(composer.send_requested)

    composer.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier))
    assert spy.count() == 1
    assert composer.toPlainText() == "first line"

    composer.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier))
    assert composer.toPlainText() == "first line\n"


def test_task_activity_is_above_the_assistant_reply_and_muted():
    app_instance()
    message = ui.MessageWidget("assistant", "Qwen is responding…")
    layout = message.layout()
    assert layout.indexOf(message.activity) < layout.indexOf(message.browser)
    assert "#taskActivity { color: #969696;" in ui.ChatWindow._load_styles()


def test_interface_icons_are_local_lucide_svgs():
    app_instance()
    icons = (
        "arrow-left", "arrow-right", "panel-left", "square-pen", "folder",
        "history", "list-checks", "sliders-horizontal", "notebook-text", "shield",
        "shield-check", "circle-check", "check", "arrow-up", "plus", "square",
        "minus", "maximize", "copy", "x", "chevron-down", "chevron-right",
    )
    for name in icons:
        assert not ui.line_icon(name).isNull(), name
    assert ui.line_icon("../QwenCodex").isNull()


def test_tooltips_and_project_memory_use_floating_dark_style():
    app_instance()
    dialog = ui.ProjectMemoryDialog("Saved notes")
    assert dialog.windowFlags() & Qt.WindowType.FramelessWindowHint
    assert dialog.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    assert dialog.editor.toPlainText() == "Saved notes"
    styles = ui.ChatWindow._load_styles()
    assert "QToolTip {\n    color: #f1f1f1;\n    background-color: #303030;" in styles
    assert "QDialog#floatingAppDialog { background: transparent; border: 0; }" in styles
    assert "QFrame#floatingDialogSurface { background: #252525; border: 1px solid #424242; border-radius: 14px; }" in styles
    assert "QListWidget::item { color: #f1f1f1;" in styles
    dialog.close()


def test_floating_dialogs_share_surface_and_settings_separate_context_and_appearance(tmp_path):
    app_instance()
    memory = ui.ProjectMemoryDialog("notes")
    context = ui.SettingsDialog(MODEL, 8, 8192)
    appearance = ui.AppSettingsDialog({"theme": "light", "accent_color": "#a78bfa", "font_size_pt": 11.5}, tmp_path)
    rename = ui.RenameChatDialog("Chat title")
    for dialog in (memory, context, appearance, rename):
        assert dialog.windowFlags() & Qt.WindowType.FramelessWindowHint
        assert dialog.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        assert dialog.findChild(ui.QFrame, "floatingDialogSurface") is not None
    assert context.windowTitle() == "Context settings"
    assert not hasattr(context, "theme_combo")
    assert appearance.windowTitle() == "Settings"
    assert appearance.theme_combo.currentData() == "light"
    assert appearance.accent_combo.currentData() == "#a78bfa"
    assert appearance.font_combo.currentData() == 11.5
    assert Path(appearance.values()["projects_path"]) == tmp_path
    assert rename.title() == "Chat title"
    for dialog in (memory, context, appearance, rename):
        dialog.close()


def test_appearance_styles_apply_theme_accent_and_font_size():
    dark = ui.ChatWindow._load_styles()
    light = ui.ChatWindow._load_styles("light", "#a78bfa", 12.5)
    assert "background: #171717;" in dark
    assert "background: #f5f5f5;" in light
    assert "QListWidget::item:selected, QMenu::item:selected { background: #a78bfa;" in light
    assert "font-size: 12.50pt;" in light


def test_window_uses_codex_brand_chat_only_sidebar_and_status_dots(tmp_path, monkeypatch):
    app_instance()
    store = Workspace(tmp_path / "LocalWorkspace")
    monkeypatch.setattr(ui, "Workspace", lambda: store)
    monkeypatch.setattr(ui.ChatWindow, "_check_status", lambda self: None)
    window = ui.ChatWindow()

    assert window.windowTitle() == "Qwen Codex"
    assert not window.windowIcon().isNull()
    assert window.windowFlags() & Qt.WindowType.FramelessWindowHint
    assert not hasattr(window, "projects_list")
    assert window.new_chat_button.text() == "New Chat"
    assert window.header_new_chat_button.toolTip() == "New Chat (Ctrl+N)"
    assert not window.minimize_button.icon().isNull()
    assert window.close_window_button.objectName() == "windowCloseButton"
    assert "QToolButton#windowCloseButton {\n    background: transparent;\n    border: 0;" in ui.ChatWindow._load_styles()
    assert window.versions_button.text() == "Versions"
    assert window.tasks_button.text() == "Plan by blocks"
    assert window.settings_button.text() == "Context settings"
    assert "QToolTip {" in QApplication.instance().styleSheet()
    assert not hasattr(window, "undo_button")
    assert set(window.access_options) == {"ask", "auto", "full"}
    assert window.access_options["ask"].isChecked()
    assert window.resize_grip is not None

    window.sidebar_button.click()
    assert not window.sidebar_visible
    assert window.sidebar.isHidden()
    window.sidebar_button.click()
    assert window.sidebar_visible
    assert not window.sidebar.isHidden()

    window._update_status(False, [])
    assert window.status_label.objectName() == "statusOffline"
    assert "not ready" in window.status_label.toolTip()
    window._update_status(True, [])
    assert window.status_label.objectName() == "statusWarning"
    assert MODEL in window.status_label.toolTip()
    window._update_status(True, [MODEL])
    assert window.status_label.objectName() == "statusOnline"
    assert "ready" in window.status_label.toolTip()
    window.close()
    window.deleteLater()
    app_instance().processEvents()


def test_right_click_delete_removes_chat_and_task_notes(tmp_path, monkeypatch):
    app_instance()
    store = Workspace(tmp_path / "LocalWorkspace")
    chat = store.new_chat(str(store.projects_dir))
    chat["messages"] = [{"role": "user", "content": "Keep this only until deletion."}]
    store.save_chat(chat)
    task_folder = store.chats_dir / chat["id"] / "Tasks" / ("a" * 32)
    task_folder.mkdir(parents=True)
    (task_folder / "Task.md").write_text("task", encoding="utf-8")
    monkeypatch.setattr(ui, "Workspace", lambda: store)
    monkeypatch.setattr(ui.ChatWindow, "_check_status", lambda self: None)
    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.Yes)
    window = ui.ChatWindow()
    window._load_chat(chat["id"])

    window._delete_chat(chat["id"])

    assert not (store.chats_dir / f"{chat['id']}.json").exists()
    assert not (store.chats_dir / chat["id"]).exists()
    assert window.chat["id"] != chat["id"]
    assert not window.conversation
    window.close()
    window.deleteLater()
    app_instance().processEvents()


def test_workspace_delete_rejects_invalid_chat_id(tmp_path):
    store = Workspace(tmp_path / "LocalWorkspace")
    try:
        store.delete_chat("../outside")
    except ValueError as exc:
        assert "Invalid chat identifier" in str(exc)
    else:
        raise AssertionError("An invalid chat id must be rejected")


def test_workspace_repository_path_and_chat_rename_survive_restart(tmp_path):
    root = tmp_path / "Install" / "LocalWorkspace"
    store = Workspace(root)
    chat = store.new_chat(str(store.projects_dir))
    chat["messages"] = [{"role": "user", "content": "original task"}]
    store.save_chat(chat)
    chats_root, versions_root = store.chats_dir, store.versions_dir
    new_projects = tmp_path / "Repos with spaces"

    store.set_projects_dir(new_projects)
    store.rename_chat(chat["id"], "Renamed repository chat")
    reopened = Workspace(root)

    assert reopened.projects_dir == new_projects.resolve()
    assert reopened.chats_dir == chats_root and reopened.versions_dir == versions_root
    saved = reopened.load_chat(chat["id"])
    assert saved["title"] == "Renamed repository chat"
    assert saved["title_custom"] is True
    assert reopened.state["last_chat"] == chat["id"]


def test_workspace_rejects_private_chat_or_backup_path_for_repository_storage(tmp_path):
    store = Workspace(tmp_path / "LocalWorkspace")
    try:
        store.set_projects_dir(store.chats_dir)
    except ValueError as exc:
        assert "private chat or version" in str(exc)
    else:
        raise AssertionError("Repository clones must not be stored with private chats")


def test_app_settings_apply_theme_accent_text_and_default_repository_path(tmp_path, monkeypatch):
    app_instance()
    store = Workspace(tmp_path / "LocalWorkspace")
    monkeypatch.setattr(ui, "Workspace", lambda: store)
    monkeypatch.setattr(ui.ChatWindow, "_check_status", lambda self: None)
    target = tmp_path / "User Repositories"

    def accept_settings(dialog):
        dialog.theme_combo.setCurrentIndex(dialog.theme_combo.findData("light"))
        dialog.accent_combo.setCurrentIndex(dialog.accent_combo.findData("#a78bfa"))
        dialog.font_combo.setCurrentIndex(dialog.font_combo.findData(12.5))
        dialog.projects_path.setText(str(target))
        return ui.QDialog.DialogCode.Accepted

    monkeypatch.setattr(ui.AppSettingsDialog, "exec", accept_settings)
    window = ui.ChatWindow()
    old_default = store.projects_dir
    window.open_settings()

    assert store.projects_dir == target.resolve()
    assert window.files.working_root == target.resolve()
    assert window.chat["project"] == str(target.resolve())
    assert store.state["settings"]["theme"] == "light"
    assert store.state["settings"]["accent_color"] == "#a78bfa"
    assert store.state["settings"]["font_size_pt"] == 12.5
    assert old_default.exists()
    assert "background: #f5f5f5;" in QApplication.instance().styleSheet()
    window.close()
    window.deleteLater()
    app_instance().processEvents()


def test_autosave_does_not_replace_a_custom_chat_title(tmp_path, monkeypatch):
    app_instance()
    store = Workspace(tmp_path / "LocalWorkspace")
    chat = store.new_chat(str(store.projects_dir))
    chat["messages"] = [{"role": "user", "content": "The generated task title"}]
    store.save_chat(chat)
    store.rename_chat(chat["id"], "My chosen name")
    monkeypatch.setattr(ui, "Workspace", lambda: store)
    monkeypatch.setattr(ui.ChatWindow, "_check_status", lambda self: None)
    def accept_rename(dialog):
        dialog.name_edit.setText("My chosen name")
        return ui.QDialog.DialogCode.Accepted
    monkeypatch.setattr(ui.RenameChatDialog, "exec", accept_rename)
    window = ui.ChatWindow()
    window._load_chat(chat["id"])
    window._rename_chat(chat["id"], "Generated task title")
    window._save_chat()
    assert store.load_chat(chat["id"])["title"] == "My chosen name"
    assert window.chat_title.text() == "My chosen name"
    window.close()
    window.deleteLater()
    app_instance().processEvents()

def test_navigation_recency_sections_and_work(tmp_path, monkeypatch):
    app_instance()
    store = Workspace(tmp_path / "LocalWorkspace")
    monkeypatch.setattr(ui, "Workspace", lambda: store)
    monkeypatch.setattr(ui.ChatWindow, "_check_status", lambda self: None)
    window = ui.ChatWindow()
    window._add_message("user", "First")
    reply = window._add_message("assistant", "Done")
    reply.append_thinking("local trace")
    reply.finish_work(219)
    assert reply.work.text() == "Worked for 3m 39s"
    assert reply.thinking_view.isHidden()
    reply.work.click()
    assert not reply.thinking_view.isHidden()
    window._save_chat()
    key = window.chat["id"]
    saved = store.load_chat(key)
    assert "local trace" not in str(saved)
    assert saved["messages"][-1]["elapsed"] == 219
    window.new_chat()
    window._add_message("user", "Second")
    window._save_chat()
    window._load_chat(key)
    window._save_chat()
    assert store.load_chat(key)["updated_at"] == saved["updated_at"]
    assert store.chats()[0]["title"] == "Second"
    window.flag_chat(key, "pinned")
    view = window.chats_list
    assert view.item(1).text() == "First"
    window.activate_row(view.item(0))
    assert view.item(1).text() == "Projects"
    window.flag_chat(key, "archived")
    assert store.load_chat(key)["archived"]
    window.show_archive(True)
    assert view.item(1).text() == "First"
    window.flag_chat(key, "archived")
    assert not store.load_chat(key)["archived"]
    window.close()
    window.deleteLater()
    app_instance().processEvents()


def test_repository_local_stage_commit_push(tmp_path, monkeypatch):
    import subprocess
    import time
    from LocalControls import RepositoryPage
    from PySide6.QtCore import QProcess
    app = app_instance()
    store = Workspace(tmp_path / "LocalWorkspace")
    monkeypatch.setattr(ui, "Workspace", lambda: store)
    monkeypatch.setattr(ui.ChatWindow, "_check_status", lambda self: None)
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    window = ui.ChatWindow()
    repo = tmp_path / "demo"
    remote = tmp_path / "origin.git"
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=tmp_path, text=True).strip()
    git("init", "--bare", str(remote))
    git("init", "-b", "main", str(repo))
    git("-C", str(repo), "config", "user.name", "Test")
    git("-C", str(repo), "config", "user.email", "test@example.org")
    git("-C", str(repo), "config", "commit.gpgsign", "false")
    git("-C", str(repo), "remote", "add", "origin", str(remote))
    window.files.working_root = repo / "sub"
    window.files.working_root.mkdir()
    (repo / "sub" / "[test] a.txt").write_text("example")
    window.repository()
    dialog = window.repo_page
    assert isinstance(dialog, RepositoryPage) and not dialog.isWindow()
    def wait():
        deadline = time.monotonic() + 15
        while dialog.proc.state() != QProcess.ProcessState.NotRunning:
            app.processEvents()
            time.sleep(.01)
            assert time.monotonic() < deadline
        assert dialog.proc.exitCode() == 0, dialog.status.toPlainText()
    wait()
    assert dialog.files.count() == 1
    dialog.files.item(0).setCheckState(Qt.CheckState.Checked)
    dialog.stage()
    wait()
    dialog.message.setText("first")
    dialog.commit()
    wait()
    assert dialog.pending
    dialog.accept_button.click()
    wait()
    dialog.push()
    wait()
    assert dialog.pending
    dialog.accept_button.click()
    wait()
    assert git("-C", str(remote), "show", "main:sub/[test] a.txt") == "example"
    window.close()
    window.deleteLater()
    app.processEvents()


def test_section_actions_work_duration_and_header(tmp_path, monkeypatch):
    from PySide6.QtTest import QTest
    app = app_instance()
    store = Workspace(tmp_path / "LocalWorkspace")
    monkeypatch.setattr(ui, "Workspace", lambda: store)
    monkeypatch.setattr(ui.ChatWindow, "_check_status", lambda self: None)
    window = ui.ChatWindow()
    window.show()
    app.processEvents()
    assert window.status_label.isHidden()
    assert window.composer.placeholderText() == "Work with Qwen Codex"
    assert window.memory_button.text().startswith("Project memory")
    view = window.chats_list
    calls = []
    monkeypatch.setattr(window, "new_project", lambda: calls.append("project"))
    monkeypatch.setattr(window, "new_chat", lambda: calls.append("chat"))
    for section in ("Projects", "Recents", "Pinned"):
        item = view.findItems(section, Qt.MatchFlag.MatchExactly)[0]
        rect = view.visualItemRect(item)
        pt = rect.center()
        pt.setX(rect.right()-23)
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=pt)
    assert calls == ["project", "chat"]
    assert window.folded == {"Pinned"}
    window._add_message("user", "Clone")
    reply = window.clone_message = window._add_message("assistant", "Done")
    window._set_processing(True)
    window._task_started -= 95
    window._finish_clone_workers_if_idle()
    assert reply.work.text() == "Worked for 1m 35s"
    assert not reply.work.isHidden()
    assert store.load_chat(window.chat["id"])["messages"][-1]["elapsed"] == 95
    window.close()
    window.deleteLater()
    app.processEvents()


def test_integrated_pages_preserve_draft_and_local_plugins(tmp_path, monkeypatch):
    app = app_instance()
    store = Workspace(tmp_path / "LocalWorkspace")
    monkeypatch.setattr(ui, "Workspace", lambda: store)
    monkeypatch.setattr(ui.ChatWindow, "_check_status", lambda self: None)
    window = ui.ChatWindow()
    window.show()
    window.composer.setPlainText("draft")
    window._save_chat()
    key = window.chat["id"]
    window.repo_button.click()
    assert window.pages.currentWidget() is window.repo_page
    assert not window.repo_page.isWindow()
    window.back_button.click()
    assert window.pages.currentIndex() == 0
    window.forward_button.click()
    assert window.pages.currentWidget() is window.repo_page
    window.repo_button.click()
    assert window.pages.currentIndex() == 0 and window.composer.toPlainText() == "draft"
    window.plugins_button.click()
    panel = window.plugins_page
    assert not panel.isWindow() and window.pages.currentWidget() is panel
    window._load_chat(key)
    assert window.pages.currentIndex() == 0
    window.plugins_button.click()
    skill = tmp_path / "Example.md"
    skill.write_text("Check links")
    monkeypatch.setattr(ui.QFileDialog, "getOpenFileName", lambda *args: (str(skill), ""))
    panel.import_skill()
    assert Workspace(store.root).state["skills"]["Example"] == "Check links"
    panel.insert.click()
    assert window.pages.currentIndex() == 0
    assert "Check links" in window.composer.toPlainText()
    window.plugins_button.click()
    panel.remove.click()
    panel.accept_button.click()
    assert Workspace(store.root).state["skills"] == {} and skill.exists()
    window.new_chat_button.click()
    assert window.chat["id"] != key and window.pages.currentIndex() == 0
    if window.repo_page.running():
        window.repo_page.proc.waitForFinished(5000)
    window.close()
    window.deleteLater()
    app.processEvents()


def test_project_card_in_window_and_sources(tmp_path, monkeypatch):
    from PySide6.QtTest import QTest
    from PySide6.QtCore import QTimer, QPoint
    app = app_instance()
    store = Workspace(tmp_path / "LocalWorkspace")
    monkeypatch.setattr(ui, "Workspace", lambda: store)
    monkeypatch.setattr(ui.ChatWindow, "_check_status", lambda self: None)
    window = ui.ChatWindow()
    window.show()
    window.composer.setPlainText("preserve")
    observed = []

    def cancel():
        shade = window.active_overlay
        observed.append((shade.card.isWindow(), shade.card.window() is window))
        QTest.mouseClick(shade, Qt.MouseButton.LeftButton, pos=QPoint(12, 12))

    QTimer.singleShot(0, cancel)
    window.new_project()
    assert observed == [(False, True)]
    assert window.active_overlay is None
    assert window.composer.toPlainText() == "preserve"

    def create():
        card = window.active_overlay.card
        card.name.setText("../invalid")
        card.create()
        observed.append(card.error.isVisible())
        card.name.setText("Calendar")
        card.create()

    QTimer.singleShot(0, create)
    window.new_project()
    assert observed[-1]
    assert window.files.working_root == store.projects_dir / "Calendar"
    sources = [tmp_path / "one", tmp_path / "two"]
    for source in sources:
        source.mkdir()
    paths = iter(sources)
    monkeypatch.setattr(ui.QFileDialog, "getExistingDirectory", lambda *a: str(next(paths)))

    def link():
        card = window.active_overlay.card
        card.name.setText("Libraries")
        card.add_folder()
        card.add_folder()
        card.create()

    QTimer.singleShot(0, link)
    window.new_project()
    assert window.files.working_root == sources[0]
    assert Workspace(store.root).state["project_sources"]["Libraries"] == list(map(str, sources))
    assert not (store.projects_dir / "Libraries").exists()
    QTimer.singleShot(0, lambda: QTest.keyClick(window.active_overlay.card, Qt.Key.Key_Escape))
    window.open_settings()
    assert window.active_overlay is None
    window.close()
    window.deleteLater()
    app.processEvents()


def test_activity_auto_expands_and_collapses_without_placeholder():
    app_instance()
    widget = ui.MessageWidget("assistant", "Qwen is responding…")
    widget.begin_work()
    widget.set_activity("Verificando cambios")
    widget.set_activity("Verificando cambios")
    assert widget.work.isChecked() and widget.browser.isHidden()
    assert widget.steps == ["Verificando cambios"] and not widget.activity.isHidden()
    assert all(button.isHidden() for button in widget.actions)
    widget.append_thinking("local trace")
    assert not widget.notes_button.isHidden() and widget.thinking_view.isHidden()
    widget.notes_button.click()
    assert not widget.thinking_view.isHidden()
    widget.set_text("Listo")
    widget.finish_work(78)
    assert widget.work.text() == "Worked for 1m 18s"
    assert widget.activity.isHidden() and not widget.browser.isHidden()
    widget.work.click()
    assert not widget.activity.isHidden()


def test_project_tree_menu_drag_and_persistence(tmp_path, monkeypatch):
    from PySide6.QtCore import QMimeData
    from PySide6.QtTest import QTest
    from Navigation import ROLE
    app = app_instance()
    store = Workspace(tmp_path / "LocalWorkspace")
    monkeypatch.setattr(ui, "Workspace", lambda: store)
    monkeypatch.setattr(ui.ChatWindow, "_check_status", lambda self: None)
    w = ui.ChatWindow()
    w.resize(1280, 890)
    w.show()
    root = store.projects_dir / "Design"
    repo = root / "nested"
    repo.mkdir(parents=True)
    store.state["project_sources"] = {"Design": [str(root)]}
    store.add_project(repo)
    outside = store.new_chat(str(store.projects_dir))
    inside = store.new_chat(str(repo))
    for chat, title in [(outside, "Outside"), (inside, "Inside")]:
        chat.update(title=title, title_custom=True, messages=[dict(role="user", content=title)])
        store.save_chat(chat)
    w._refresh_navigation()
    app.processEvents()
    view = w.chats_list
    def find(name):
        return view.findItems(name, Qt.MatchFlag.MatchExactly)
    def click(name):
        pos = view.visualItemRect(find(name)[0]).center()
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=pos)
        app.processEvents()
    before = w.chat["id"], w.files.working_root
    monkeypatch.setattr(w, "choose_folder", lambda *args: (_ for _ in ()).throw(AssertionError("folder chooser")))
    assert not find("Inside")
    click("Design")
    assert find("Inside")[0].data(ROLE+4) == str(root)
    click("Design")
    assert not find("Inside") and (w.chat["id"], w.files.working_root) == before
    assert view.viewport().acceptDrops()
    data = QMimeData()
    data.setData(view.mime, outside["id"].encode())
    class Drop:
        def source(self): return view
        def mimeData(self): return data
        def position(self): return view.visualItemRect(find("Design")[0]).center().toPointF()
        def setDropAction(self, action): assert action == Qt.DropAction.MoveAction
        def accept(self): self.accepted = True
    event = Drop()
    view.dragMoveEvent(event)
    assert view.target == str(root)
    view.dropEvent(event)
    assert event.accepted and len(find("Outside")) == 1
    assert find("Outside")[0].data(ROLE+4) == str(root)
    saved = store.load_chat(outside["id"])
    assert saved["project"] == str(root) and saved["updated_at"] == outside["updated_at"]
    assert saved["messages"] == outside["messages"]
    click("Outside")
    assert w.files.working_root == root
    w.composer.setPlainText("draft")
    from PySide6.QtCore import QTimer
    def select_move():
        menu = app.activePopupWidget()
        menu.close()
        submenu = next(a.menu() for a in menu.actions() if a.text() == "Move to project")
        next(a for a in submenu.actions() if a.text() == "Remove from project").trigger()
    QTimer.singleShot(30, select_move)
    w.chat_menu(outside["id"], w.pos())
    assert find("Outside")[0].data(ROLE+4) is None
    assert store.load_chat(outside["id"])["draft"] == "draft"
    assert str(root) in Workspace(store.root).state["expanded_projects"]
    w.close()
    w.deleteLater()
    app.processEvents()

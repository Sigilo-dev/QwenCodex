from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QLockFile
from PySide6.QtGui import QFontDatabase, QIcon
from pathlib import Path
from PySide6.QtWidgets import QMessageBox

from ChatWindow import ChatWindow
from Workspace import Workspace, MODEL, save_json
from LocalRuntime import LocalRuntime


def main() -> int:
    app = QApplication(sys.argv)
    font_path = Path("C:/Windows/Fonts/segoeui.ttf")
    if font_path.exists():
        QFontDatabase.addApplicationFont(str(font_path))
    check = next((value.split("=", 1)[1] for value in sys.argv if value.startswith("--check-runtime=")), None)
    if check:
        save_json(Path(check), {"qtwidgets": True, "model": MODEL})
        return 0
    app.setApplicationName("Qwen Codex")
    app.setOrganizationName("QwenLocal")
    app.setOrganizationDomain("localhost")
    icon_path = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / "QwenCodex.ico"
    app.setWindowIcon(QIcon(str(icon_path)))
    try:
        workspace = Workspace()
        lock = QLockFile(str(workspace.root / "app.lock"))
        lock.setStaleLockTime(0)
        if not lock.tryLock(100):
            QMessageBox.information(None, "Qwen Codex", "Qwen Codex is already open from this installation.")
            return 0
        window = ChatWindow()
    except Exception as exc:
        QMessageBox.critical(None, "Qwen Codex", f"Could not open local installation storage. Choose a folder where you can write.\n\n{exc}")
        return 1
    if sys.platform == "win32":
        import ctypes
        enabled = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(int(window.winId()), 20, ctypes.byref(enabled), ctypes.sizeof(enabled))
    window.show()
    runtime = LocalRuntime()
    try:
        runtime.start()
        return app.exec()
    finally:
        runtime.stop()
        lock.unlock()


if __name__ == "__main__":
    raise SystemExit(main())

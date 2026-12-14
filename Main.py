from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QLockFile
from PySide6.QtGui import QFontDatabase, QIcon
from pathlib import Path
from Overlays import MessageBox as QMessageBox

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
        from RepositoryIntelligence import runtime_capabilities
        from WebResearch import packaged_check
        web = packaged_check()
        save_json(Path(check), {"qtwidgets": True, "model": MODEL, "web": web, **runtime_capabilities()})
        if not all(web.values()):
            return 1
        return 0
    repository_check = next((value.split("=", 1)[1] for value in sys.argv if value.startswith("--check-repository=")), None)
    if repository_check:
        from RepositoryIntelligence import packaged_smoke_check
        save_json(Path(repository_check), packaged_smoke_check())
        return 0
    ollama_check = next((value.split("=", 1)[1] for value in sys.argv if value.startswith("--check-ollama=")), None)
    if ollama_check:
        from OllamaClient import OllamaClient
        try:
            client = OllamaClient()
            models = client.check()
            response = client.chat([{"role": "user", "content": "Return JSON with message set to local ready."}], MODEL, 8192,
                                   schema={"type": "object", "required": ["message"], "properties": {"message": {"type": "string"}}})
            save_json(Path(ollama_check), {"models": models, "response": response})
            return 0
        except Exception as exc:
            save_json(Path(ollama_check), {"error": str(exc)})
            return 1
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
            app.setStyleSheet(ChatWindow._load_styles())
            QMessageBox.information(None, "Qwen Codex", "Qwen Codex is already open from this installation.")
            return 0
        window = ChatWindow()
    except Exception as exc:
        app.setStyleSheet(ChatWindow._load_styles())
        QMessageBox.warning(None, "Qwen Codex", f"Could not open local installation storage. Choose a folder where you can write.\n\n{exc}")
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

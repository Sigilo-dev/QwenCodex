from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from ChatWindow import ChatWindow


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Qwen Local")
    app.setOrganizationName("QwenLocal")
    app.setOrganizationDomain("localhost")
    window = ChatWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

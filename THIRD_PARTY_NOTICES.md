# Third-party notices

Qwen Codex bundles Python, PySide6/Qt, Shiboken, and the PyInstaller bootloader.

- Python is distributed under the PSF license. The license text is included in `Licenses/Python.txt`. Sources: https://www.python.org/downloads/source/
- PySide6, Shiboken, and Qt modules are distributed under their respective open-source licenses, including LGPLv3. The applicable license texts and original notices are included in `Licenses`. Sources: https://code.qt.io/cgit/pyside/pyside-setup.git/ and https://code.qt.io/cgit/qt/
- PyInstaller is distributed under the GPL with an exception for distributing bundled applications: https://pyinstaller.org/en/stable/license.html
- The interface icons are from the Lucide collection available through [Yesicon](https://yesicon.app/es/lucide) and are bundled as local SVG files. Lucide's ISC license and the MIT license for icons derived from Feather are included in `Licenses/Lucide-ISC.txt` and `Licenses/Feather-MIT.txt`. Sources: https://lucide.dev/license and https://api.iconify.design/lucide/.

The installer does not bundle Qwen weights or Ollama. It can copy an existing local engine/model selected by the user. Their licenses and terms remain those of the original engine and model.

Repository Intelligence bundles the MIT-licensed Tree-sitter Python binding and Python, JavaScript, TypeScript, JSON, HTML, CSS, C and C++ grammar wheels pinned in Requirements.txt. Original copyright and license texts from each wheel are included under `Licenses/tree_sitter*.dist-info`. Sources: https://github.com/tree-sitter/py-tree-sitter and https://github.com/tree-sitter. Optional installed ripgrep and language servers retain their own licenses; they are not redistributed by this installer. Other coding applications listed in RepositoryIntelligence.md are conceptual references only.

## TypeScript 5.9.3

Copyright Microsoft Corporation. Distributed under Apache License 2.0.
The installer bundles the TypeScript compiler library, LICENSE.txt and ThirdPartyNoticeText.txt under _internal/Compiler/node_modules/typescript. Source is available at https://github.com/microsoft/TypeScript/tree/v5.9.3.

# Dependencias distribuidas

Qwen Local incluye Python, PySide6/Qt, Shiboken y el cargador de PyInstaller.

- Python: licencia PSF; se adjunta su texto en Licenses/Python.txt. Fuentes: https://www.python.org/downloads/source/
- PySide6, Shiboken y los módulos Qt: licencias de código abierto de sus respectivos paquetes, incluida LGPLv3. Textos LGPL/GPL adjuntos y avisos originales en Licenses. Fuentes y licencias: https://code.qt.io/cgit/pyside/pyside-setup.git/ y https://code.qt.io/cgit/qt/ . La versión usada está fijada en Requirements.txt. Las bibliotecas se distribuyen como DLL separadas, sustituibles por versiones compatibles; no se impide su modificación para depuración conforme a sus licencias.
- PyInstaller: GPL con excepción para distribuir aplicaciones empaquetadas. https://pyinstaller.org/en/stable/license.html

El instalador no distribuye pesos de Qwen ni Ollama; puede copiar una instalación local elegida por el usuario. Sus licencias y condiciones siguen siendo las del motor y modelo originales.

from __future__ import annotations

import os
import subprocess

from OllamaClient import OllamaClient, OllamaError
from Workspace import installation_dir


class LocalRuntime:
    """Start only the installed Ollama engine with fixed arguments, bound to localhost."""

    def __init__(self):
        self.process = None

    def start(self):
        try:
            OllamaClient().check()
            return
        except OllamaError:
            pass
        root = installation_dir()
        executable = root / "OllamaRuntime" / "ollama.exe"
        if not executable.is_file():
            return
        env = os.environ.copy()
        env.update(OLLAMA_HOST="127.0.0.1:11434", OLLAMA_MODELS=str(root / "models"), OLLAMA_NO_CLOUD="1",
                   OLLAMA_FLASH_ATTENTION="1", OLLAMA_KV_CACHE_TYPE="q8_0",
                   OLLAMA_NUM_PARALLEL="1", OLLAMA_MAX_LOADED_MODELS="1")
        try:
            self.process = subprocess.Popen(
                [str(executable), "serve"], cwd=str(executable.parent), env=env,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                shell=False, creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
        except OSError:
            self.process = None  # The UI remains usable and reports Ollama offline.

    def stop(self):
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()

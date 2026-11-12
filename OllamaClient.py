from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
import threading
from typing import Callable

from PySide6.QtCore import QThread, Signal

OLLAMA_URL = "http://127.0.0.1:11434"


class OllamaError(RuntimeError):
    pass


class OllamaClient:
    def __init__(self, base_url: str = OLLAMA_URL):
        self.base_url = base_url.rstrip("/")
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self.cancelled = threading.Event()
        self.response = None

    def cancel(self):
        self.cancelled.set()
        if self.response is not None:
            threading.Thread(target=self.response.close, daemon=True).start()

    def check(self) -> list[str]:
        request = urllib.request.Request(
            f"{self.base_url}/api/tags",
            headers={"Accept": "application/json"},
            method="GET",
        )
        try:
            with self.opener.open(request, timeout=2) as response:
                payload = json.loads(response.read().decode("utf-8"))
            return [item.get("name", "") for item in payload.get("models", []) if item.get("name")]
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            raise OllamaError("Ollama no está disponible en 127.0.0.1:11434.") from exc

    def chat(
        self,
        messages: list[dict[str, str]],
        model: str,
        num_ctx: int,
        on_text: Callable[[str], None] | None = None,
    ) -> dict:
        self.cancelled.clear()
        body = {
            "model": model,
            "messages": messages,
            "stream": True,
            "format": "json",
            "think": False,
            "options": {
                "temperature": 0.15,
                "num_ctx": num_ctx,
                "num_predict": max(512, min(4096, num_ctx // 2)),
            },
            "keep_alive": "5m",
        }
        request = urllib.request.Request(
            f"{self.base_url}/api/chat",
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "application/x-ndjson"},
            method="POST",
        )
        pieces: list[str] = []
        last_displayed = ""
        try:
            response = self.opener.open(request, timeout=120)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:800]
            raise OllamaError(f"Ollama devolvió HTTP {exc.code}: {detail}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise OllamaError(
                "No se pudo conectar con Ollama. Inicia Ollama y verifica que esté usando 127.0.0.1:11434."
            ) from exc

        try:
            self.response = response
            with response:
                for raw_line in response:
                    if self.cancelled.is_set():
                        raise OllamaError("Solicitud detenida por el usuario.")
                    if not raw_line.strip():
                        continue
                    try:
                        event = json.loads(raw_line.decode("utf-8"))
                    except (UnicodeDecodeError, ValueError) as exc:
                        raise OllamaError("Ollama envió una respuesta de streaming no válida.") from exc
                    if event.get("error"):
                        raise OllamaError(str(event["error"]))
                    message = event.get("message") or {}
                    content = message.get("content", "")
                    if content:
                        pieces.append(content)
                        if on_text:
                            partial = self._partial_message("".join(pieces))
                            if partial is not None and partial.startswith(last_displayed):
                                delta = partial[len(last_displayed):]
                                if delta:
                                    on_text(delta)
                                last_displayed = partial
                    if event.get("done"):
                        break
        except (urllib.error.URLError, OSError) as exc:
            raise OllamaError("La conexión con Ollama se interrumpió durante la respuesta.") from exc
        finally:
            self.response = None

        raw_text = "".join(pieces).strip()
        if not raw_text:
            raise OllamaError("Ollama terminó sin devolver contenido.")
        try:
            result = json.loads(raw_text)
        except ValueError:
            cleaned = re.sub(r"^\s*\x60{3}(?:json)?\s*|\s*\x60{3}\s*$", "", raw_text, flags=re.I)
            try:
                result = json.loads(cleaned)
            except ValueError as exc:
                raise OllamaError("Qwen no devolvió la respuesta JSON esperada.") from exc
        if not isinstance(result, dict):
            raise OllamaError("Qwen devolvió una respuesta JSON con formato incorrecto.")
        return result

    @staticmethod
    def _partial_message(raw: str) -> str | None:
        match = re.search(r'"message"\s*:\s*"', raw)
        if not match:
            return None
        start = match.end()
        escaped = False
        end = len(raw)
        for index in range(start, len(raw)):
            char = raw[index]
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                end = index
                break
        fragment = raw[start:end]
        try:
            return json.loads('"' + fragment + '"')
        except ValueError:
            return None


class OllamaStatusWorker(QThread):
    status = Signal(bool, list)

    def __init__(self, client: OllamaClient):
        super().__init__()
        self.client = client

    def run(self):
        try:
            self.status.emit(True, self.client.check())
        except OllamaError:
            self.status.emit(False, [])

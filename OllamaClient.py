from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
import threading
import time
from typing import Callable

from PySide6.QtCore import QThread, Signal

OLLAMA_URL = "http://127.0.0.1:11434"


class _RepeatedThinking(Exception):
    pass


def repeated_thinking(text):
    # Three identical long spans, even when the stream splits a sentence.
    words = " ".join(text.casefold().split())
    return any(words[-size:] * 3 == words[-3 * size:]
               for size in range(80, min(len(words) // 3, 1200) + 1))


def expanded_context(current, model_limit=0):
    ceiling = min(model_limit or 32768, 32768)
    return max(current, min(ceiling, max(16384, current * 2)))


class OllamaError(RuntimeError):
    pass


class OllamaResponseError(OllamaError):
    def __init__(self, message: str, code: str, metadata: dict, *, partial_text=""):
        super().__init__(message)
        self.code, self.metadata = code, metadata
        self.partial_text = partial_text


class _OptionRejected(Exception):
    pass


def _rejected_option(detail, body):
    lowered = detail.casefold()
    if (body["think"] and ("think" in lowered or "reasoning" in lowered)
            and any(word in lowered for word in ("not support", "unsupported", "unknown", "not available"))):
        return "think"
    if "draft_num_predict" in body["options"] and _draft_option_rejected(detail):
        return "draft_num_predict"
    return None


def _draft_option_rejected(detail: str) -> bool:
    text = detail.casefold()
    return (any(key in text for key in ("draft_num_predict", "draft-mtp", "speculative", "mtp"))
            and any(word in text for word in ("unsupported", "not supported", "unknown",
                                              "invalid option", "unrecognized", "not available")))


# A single local generation at a time across foreground and background clients.
_inference = threading.Lock()


class OllamaClient:
    def __init__(self, base_url: str = OLLAMA_URL):
        self.base_url = base_url.rstrip("/")
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self.cancelled = threading.Event()
        self.response = None
        self.active_context = 0
        self.model_limits = {}
        self.mtp_enabled = False
        self.on_thinking: Callable[[str], None] | None = None
        self._mtp_unavailable = set()
        self._thinking_unavailable = set()

    def model_context(self, model):
        if model not in self.model_limits:
            try:
                request = urllib.request.Request(
                    f"{self.base_url}/api/show", data=json.dumps({"model": model}).encode(),
                    headers={"Content-Type": "application/json"})
                with self.opener.open(request, timeout=1) as response:
                    info = json.load(response)["model_info"]
                limit = int(info[info["general.architecture"] + ".context_length"])
                if limit > 0:
                    self.model_limits[model] = limit
            except (OSError, KeyError, TypeError, ValueError):
                return 0
        return self.model_limits.get(model, 0)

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

    def allocation(self, model):
        """Read model placement only. No prompts or responses are requested."""
        self.active_context = 0
        try:
            req = urllib.request.Request(f"{self.base_url}/api/ps")
            with self.opener.open(req, timeout=0.8) as response:
                models = json.load(response)["models"]
            for item in models:
                if item.get("name") == model:
                    self.active_context = int(item.get("context_length") or 0)
                    return allocation_label(item)
            return "", "Modelo en espera. Se carga al enviar una consulta."
        except (OSError, KeyError, TypeError, ValueError, AttributeError):
            return "", "No se pudo consultar la distribución de memoria."

    def chat(
        self,
        messages: list[dict[str, str]],
        model: str,
        num_ctx: int,
        on_text: Callable[[str], None] | None = None,
        schema: dict | None = None,
        on_progress: Callable[[str], None] | None = None,
        *, document=False, direct=False,
    ) -> dict:
        self.cancelled.clear()
        while not _inference.acquire(timeout=0.1):
            if self.cancelled.is_set():
                raise OllamaError("Solicitud detenida en cola.")
        try:
            if self.cancelled.is_set():
                raise OllamaError("Solicitud detenida en cola.")
            return self._generate(messages, model, num_ctx, on_text, schema, on_progress, document, direct)
        finally:
            _inference.release()

    def _generate(self, messages, model, num_ctx, on_text, schema, on_progress, document, direct):
        body = {
            "model": model,
            "messages": messages,
            "stream": True,
            "format": schema or "json",
            "think": not direct and self.on_thinking is not None and model not in self._thinking_unavailable,
            "options": {
                "temperature": 0.15,
                "num_ctx": num_ctx,
                "num_predict": max(512, min(12288, num_ctx // 2)),
            },
            "keep_alive": "5m",
        }
        if document:
            body.pop("format")
            body["options"]["num_predict"] = max(512, min(18432, num_ctx - 1536))
        attempted = self.mtp_enabled and model not in self._mtp_unavailable
        if attempted:
            body["options"]["draft_num_predict"] = 3
        while True:
            mtp = "requested" if "draft_num_predict" in body["options"] else "fallback" if self.mtp_enabled else "off"
            try:
                return self._collect_chat(body, on_text, on_progress, document, mtp)
            except _RepeatedThinking:
                if self.cancelled.is_set():
                    raise OllamaError("Solicitud detenida por el usuario.")
                body["think"] = False
                if on_progress:
                    on_progress("El razonamiento se prolongó o se repitió. Reintentando una vez sin razonamiento adicional…")
            except _OptionRejected as exc:
                if self.cancelled.is_set():
                    raise OllamaError("Solicitud detenida por el usuario.")
                if exc.args[0] == "think":
                    self._thinking_unavailable.add(model)
                    body["think"] = False
                    notice = "Este modelo no ofrece razonamiento separado. Continuando con la tarea…"
                else:
                    self._mtp_unavailable.add(model)
                    del body["options"]["draft_num_predict"]
                    notice = "Ollama rechazó MTP. Continuando con la configuración estándar…"
                if on_progress:
                    on_progress(notice)

    def _collect_chat(self, body, on_text, on_progress, document, mtp):
        request = urllib.request.Request(
            f"{self.base_url}/api/chat",
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "application/x-ndjson"},
            method="POST",
        )
        pieces: list[str] = []
        last_displayed = ""
        final_event = None
        received = 0
        next_update = 0
        next_text_update = 0.0
        started = time.monotonic()
        first_content_ms = None
        next_thinking_update = 0.0
        thinking_batch = []
        thinking_chars = 0
        schema = body.get("format")
        edit_request = isinstance(schema, dict) and "edits" in schema.get("properties", {})
        recent_thought = ""
        next_check = 512

        def flush_thinking():
            if body["think"] and thinking_batch and self.on_thinking:
                self.on_thinking("".join(thinking_batch))
                thinking_batch.clear()

        def show_text(raw):
            nonlocal last_displayed
            if on_text:
                partial = self._partial_message(raw)
                if partial is not None and partial.startswith(last_displayed):
                    delta = partial[len(last_displayed):]
                    if delta:
                        on_text(delta)
                    last_displayed = partial

        try:
            response = self.opener.open(request, timeout=120)
        except urllib.error.HTTPError as exc:
            with exc:
                detail = exc.read(800).decode("utf-8", errors="replace")
            option = _rejected_option(detail, body) if exc.code in {400, 422, 500} else None
            if option:
                raise _OptionRejected(option) from exc
            raise OllamaError(f"Ollama devolvió HTTP {exc.code}: {detail}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise OllamaError(
                "No se pudo conectar con Ollama. Inicia Ollama y verifica que esté usando 127.0.0.1:11434."
            ) from exc

        try:
            self.response = response
            if on_progress:
                on_progress("Ollama connected. Receiving the response...")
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
                        detail = str(event["error"])
                        option = _rejected_option(detail, body) if not pieces and not thinking_chars else None
                        if option:
                            raise _OptionRejected(option)
                        raise OllamaError(detail)
                    message = event.get("message") or {}
                    thinking = message.get("thinking")
                    if body["think"] and isinstance(thinking, str) and thinking:
                        thinking_chars += len(thinking)
                        if not pieces:
                            recent_thought = (recent_thought + thinking)[-4096:]
                            if thinking_chars >= next_check:
                                next_check = thinking_chars + 64
                                if repeated_thinking(recent_thought) or (edit_request and thinking_chars >= 5200):
                                    raise _RepeatedThinking
                        thinking_batch.append(thinking)
                        now = time.monotonic()
                        if now >= next_thinking_update:
                            flush_thinking()
                            if on_progress and next_thinking_update == 0:
                                on_progress("Qwen está razonando…")
                            next_thinking_update = now + 0.15
                    content = message.get("content", "")
                    if content:
                        if first_content_ms is None:
                            first_content_ms = round((time.monotonic() - started) * 1000, 2)
                        pieces.append(content)
                        received += len(content)
                        if on_progress and received >= next_update:
                            on_progress(f"Receiving structured response... {received:,} characters.")
                            next_update = received + 512
                        if on_text and time.monotonic() >= next_text_update:
                            show_text("".join(pieces))
                            next_text_update = time.monotonic() + 0.05
                    if event.get("done"):
                        final_event = event
                        break
        except (urllib.error.URLError, OSError) as exc:
            if self.cancelled.is_set():
                raise OllamaError("Solicitud detenida por el usuario.") from exc
            raise OllamaError("La conexión con Ollama se interrumpió durante la respuesta.") from exc
        except AttributeError as exc:
            # HTTPResponse may clear its buffered reader while another thread iterates it.
            if self.cancelled.is_set():
                raise OllamaError("Solicitud detenida por el usuario.") from exc
            raise
        finally:
            self.response = None

        if self.cancelled.is_set():
            raise OllamaError("Solicitud detenida por el usuario.")
        flush_thinking()
        raw_text = "".join(pieces).strip()
        show_text(raw_text)
        metrics = ("done_reason", "eval_count", "prompt_eval_count", "total_duration",
                   "load_duration", "prompt_eval_duration", "eval_duration")
        metadata = {key: (final_event or {}).get(key) for key in metrics}
        metadata.update(response_chars=len(raw_text), requested_context=body["options"]["num_ctx"],
                        mtp=mtp, first_content_ms=first_content_ms,
                        thinking_chars=thinking_chars, output_budget=body["options"]["num_predict"])
        if final_event is None:
            raise OllamaResponseError("La conexión terminó antes de completar la propuesta. No se aplicaron cambios.", "incomplete_stream", metadata)
        if final_event.get("done_reason") == "length":
            raise OllamaResponseError(
                f"La respuesta alcanzó el límite de salida ({body['options']['num_predict']} tokens) y quedó incompleta. La respuesta parcial no se aplicó.",
                "output_limit", metadata, partial_text=raw_text if document else "",
            )
        if not raw_text:
            raise OllamaError("Ollama terminó sin devolver contenido.")
        if document:
            return {"content": raw_text, "_ollama": metadata}
        try:
            result = json.loads(raw_text)
        except ValueError:
            cleaned = re.sub(r"^\s*\x60{3}(?:json)?\s*|\s*\x60{3}\s*$", "", raw_text, flags=re.I)
            try:
                result = json.loads(cleaned)
            except ValueError as exc:
                raise OllamaResponseError(
                    f"Qwen terminó, pero la propuesta no tiene JSON válido (línea {exc.lineno}, columna {exc.colno}). No se aplicaron cambios.",
                    "invalid_json", metadata,
                ) from exc
        if not isinstance(result, dict):
            raise OllamaResponseError("Qwen devolvió una lista o un valor en lugar de una propuesta JSON. No se aplicaron cambios.", "invalid_shape", metadata)
        result["_ollama"] = metadata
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


def allocation_label(item):
    size = int(item["size"])
    vram = int(item["size_vram"])
    if size <= 0 or not 0 <= vram <= size:
        return "", "Sin medición de memoria."
    percent = vram * 100 // size
    label = f"GPU {percent}%" if vram else "CPU"
    detail = (f"{label} · VRAM {vram / 2**30:.2f} GiB · RAM {(size - vram) / 2**30:.2f} GiB"
              f" · Contexto {item.get('context_length', '?')} tokens (según Ollama)")
    return label, detail


class OllamaStatusWorker(QThread):
    placement = Signal(str, str)
    context = Signal(int, int)
    status = Signal(bool, list)

    def __init__(self, client: OllamaClient, model=""):
        super().__init__()
        self.client = client
        self.model = model

    def run(self):
        try:
            models = self.client.check()
            self.status.emit(True, models)
            if self.model in models:
                self.placement.emit(*self.client.allocation(self.model))
                self.context.emit(self.client.model_context(self.model), self.client.active_context)
        except OllamaError:
            self.status.emit(False, [])

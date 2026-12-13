"""Local dictation. Microphone capture starts only on a button press."""
import io
import re
import math
import sys
import tempfile
import wave
from array import array
from collections import deque
from pathlib import Path
from Overlays import MessageBox as QMessageBox

from PySide6.QtCore import QProcess, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QWidget


def runtime():
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / ("voice" if getattr(sys, "frozen", False) else "downloads/voice")


LANGUAGES = {"es": "Español", "en": "English", "pt": "Português", "fr": "Français",
             "it": "Italiano", "ca": "Català", "auto": "Auto"}
MODEL_FILE = "small-q5_1.bin"


def arguments(output, language="es"):
    language = language if language in LANGUAGES else "es"
    args = ["-ng", "-t", "6", "-m", str(runtime() / MODEL_FILE), "-nt", "-np",
            "-otxt", "-of", str(output), "-l", language, "-f", "-", "-bs", "3", "-bo", "3", "-sns"]
    if language in ("es", "en"):
        args += ["--prompt", ("GitHub, Git, Python, JavaScript, HTML, CSS, commit, push, pull request, Qwen Codex, Windows."
                              if language == "es" else "Code, GitHub, branches, commits, tests, files, Python, Qwen Codex.")]
    return args


# A correction is only unambiguous when it restarts the same phrase or
# substitutes a value of the same type. Never discard negations or file paths.
_REPAIR = re.compile(
    r"(?i)(?:\s*[,.;:…!?–—-]\s*|\s+)(?:no,\s+(?=perd[oó]n|mejor dicho|quise decir))?"
    r"(?:perd[oó]n|mejor dicho|no,\s+mejor|no,(?=\s)|quise decir|quiero decir|rectifico|corrijo|digo|"
    r"sorry|I meant|I mean|rather|pardon|je veux dire|desculpa|quero dizer|scusa|volevo dire)"
    r"(?:\s*[,.:…–—-]\s*|\s+)")
_WORD = re.compile(r"\d+(?:[.,]\d+)*|[^\W\d_]+", re.UNICODE)
_PROTECTED = re.compile(r'(?i)[\\/@"\x60“”<>_]|[a-z]\.[a-z]|\b(?:literalmente|literal|verbatim|repite|repeat)\b')
_NEGATIVE = re.compile(r"(?i)\b(?:no|sin|ni|nunca|jamás|tampoco|not|never|without|don't|do not|non|pas|não)\b")
_VALUES = (set("izquierda derecha arriba abajo left right top bottom".split()),
           set("rojo verde azul blanco negro gris naranja amarillo morado rosa red green blue white black gray yellow".split()),
           set("lunes martes miércoles jueves viernes sábado domingo monday tuesday wednesday thursday friday saturday sunday".split()),
           set("uno dos tres cuatro cinco seis siete ocho nueve diez one two three four five six seven eight nine ten".split()))


def _restart(before, after):
    left = list(_WORD.finditer(before))[-12:]
    right = list(_WORD.finditer(after))[:12]
    if not left or not right:
        return None
    first = right[0][0].casefold()
    for i, token in enumerate(left):
        if token[0].casefold() != first:
            continue
        fragment = before[token.start():]
        if re.search(r"[;!?]|\.(?!\d)|\b(?:y|and|pero|but|luego|then)\b", fragment, re.I):
            continue
        common = 0
        for old, new in zip(left[i:], right):
            if old[0].casefold() != new[0].casefold():
                break
            common += 1
        if common >= 2 or (common == 1 and first in {"el", "la", "los", "las", "the", "en", "a", "para", "in", "on", "to"}):
            if len(right) >= min(2, len(left)-i):
                return token.start()
    last = left[-1][0].casefold()
    if (last[0].isdigit() and first[0].isdigit()) or any(last in group and first in group for group in _VALUES):
        return left[-1].start()
    return None


def clean_transcript(text):
    text = text.strip()
    if _PROTECTED.search(text):
        return text
    for match in reversed(list(_REPAIR.finditer(text))):
        before, after = text[:match.start()], text[match.end():]
        start = _restart(before, after)
        if re.search(r"\bno,\s*$", match[0], re.I) and start is not None:
            # Bare "no" may introduce a prohibition, never drop a whole clause.
            if len(_WORD.findall(before[start:])) != 1:
                continue
        if start is None or _NEGATIVE.search(before[start:]) or _NEGATIVE.match(after):
            continue
        if before[start].isupper() and after[:1].islower():
            after = after[0].upper() + after[1:]
        text = before[:start] + after
    # Collapse immediate recognition loops only for complete multi-word phrases.
    if _NEGATIVE.search(text):
        return text
    return re.sub(r"(?i)(?<!\w)((?:\w+[ \t]+){2,9}\w+)(?:[,\s]+\1)+(?!\w)",
                  r"\1", text)


class PauseDetector:
    """Measure captured audio time, independent of UI timer scheduling."""
    def __init__(self):
        self.voiced = self.quiet = self.peak = 0

    def feed(self, pcm, duration):
        samples = array("h", pcm[:len(pcm)//2*2])
        if not samples:
            return False
        self.peak = max(self.peak, max(map(abs, samples)))
        rms = math.sqrt(sum(x*x for x in samples)/len(samples))
        if rms >= 260:
            self.voiced += duration
            self.quiet = 0
        else:
            self.quiet += duration
        return self.voiced >= 350_000 and self.quiet >= 3_000_000


def wav_bytes(pcm, rate, channels):
    stream = io.BytesIO()
    with wave.open(stream, "wb") as writer:
        writer.setnchannels(channels)
        writer.setsampwidth(2)
        writer.setframerate(rate)
        writer.writeframes(pcm)
    return stream.getvalue()


class Waveform(QWidget):
    def __init__(self):
        super().__init__()
        self.levels = deque([0] * 160, maxlen=160)
        self.setMinimumHeight(36)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor("#969696"), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        y = self.height() // 2
        for i, peak in enumerate(reversed(self.levels)):
            x = self.width() - 3 - i * 6
            if x < 0:
                break
            h = min(y-2, int(peak**.5 * 22))
            p.drawLine(x, y-h, x, y+h)
        p.end()


class Dictation(QFrame):
    activeChanged = Signal(bool)
    ready = Signal(str, bool)

    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.source = self.process = self.temp = None
        self.audio = bytearray()
        self.detector = PauseDetector()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.read_audio)
        self.setObjectName("dictation")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.graph = Waveform()
        self.stop_button = owner._icon_button("square", "Stop and insert text", lambda: self.stop(False))
        self.submit = owner._icon_button("arrow-up", "Transcribe and send", lambda: self.stop(True))
        layout.addWidget(owner._icon_button("x", "Cancel dictation", self.cancel))
        layout.addWidget(self.graph, 1)
        layout.addWidget(self.stop_button)
        layout.addWidget(self.submit)
        self.hide()

    def start(self):
        if self.source or self.process or self.owner._busy():
            return
        from PySide6.QtMultimedia import QMediaDevices, QAudioFormat, QAudioSource, QtAudio
        device = QMediaDevices.defaultAudioInput()
        if device.isNull():
            QMessageBox.warning(self.owner, "Microphone", "No hay un micrófono disponible.")
            return
        fmt = QAudioFormat()
        fmt.setChannelCount(1)
        fmt.setSampleRate(16000)
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        if not device.isFormatSupported(fmt):
            fmt.setSampleRate(device.preferredFormat().sampleRate())
            fmt.setChannelCount(min(2, device.preferredFormat().channelCount()))
        if not (runtime() / MODEL_FILE).is_file():
            QMessageBox.warning(self.owner, "Whisper", "Falta el modelo de dictado Whisper Small.")
            return
        if not device.isFormatSupported(fmt) or not (runtime() / "whisper-cli.exe").is_file():
            QMessageBox.warning(self.owner, "Whisper", "Comprueba el micrófono PCM y la instalación de Whisper.")
            return
        self.detector = PauseDetector()
        self.settings = dict(self.owner.workspace.state.get("settings", {}))
        self.source = QAudioSource(device, fmt, self)
        self.source.setBufferSize(fmt.bytesForDuration(500_000))
        self.device = self.source.start()
        if self.device is None or self.source.error() != QtAudio.Error.NoError:
            self.cancel()
            QMessageBox.warning(self.owner, "Microphone", "Windows no permitió iniciar la grabación.")
            return
        self.audio.clear()
        self.graph.levels = deque([0]*160, maxlen=160)
        self.stop_button.setEnabled(True)
        self.submit.setEnabled(True)
        self.timer.start(50)
        self.activeChanged.emit(True)

    def read_audio(self):
        if not self.source:
            return
        data = bytes(self.device.readAll())
        self.audio.extend(data)
        if len(data) > 1:
            self.graph.levels.append(max(map(abs, array("h", data[:len(data)//2*2]))) / 32768)
            self.graph.update()
        fmt = self.source.format()
        paused = self.detector.feed(data, fmt.durationForBytes(len(data)))
        if paused and self.settings.get("dictation_pause", True):
            # Leave a short tail for the final consonants. Never auto-send.
            del self.audio[-fmt.bytesForDuration(2_500_000):]
            self.stop(False)
        elif fmt.durationForBytes(len(self.audio)) >= 120_000_000:
            self.stop(False)

    def release(self):
        self.timer.stop()
        if self.source:
            self.source.stop()
            self.source.deleteLater()
            self.source = None

    def cancel(self):
        self.release()
        self.audio.clear()
        if self.process:
            proc, self.process = self.process, None
            proc.kill()
            proc.waitForFinished(2000)
            proc.deleteLater()
        self.reset()

    def reset(self):
        if self.temp:
            self.temp.cleanup()
            self.temp = None
        if self.process:
            self.process.deleteLater()
            self.process = None
        self.owner.statusBar().clearMessage()
        self.activeChanged.emit(False)

    def stop(self, send):
        if not self.source:
            return
        fmt = self.source.format()
        tail = bytes(self.device.readAll())
        self.audio.extend(tail)
        self.detector.feed(tail, fmt.durationForBytes(len(tail)))
        self.release()
        if fmt.durationForBytes(len(self.audio)) < 300000 or self.detector.peak < 33:
            self.cancel()
            return
        payload = wav_bytes(self.audio, fmt.sampleRate(), fmt.channelCount())
        self.audio.clear()
        self.stop_button.setEnabled(False)
        self.submit.setEnabled(False)
        self.owner.statusBar().showMessage("Transcribiendo con Whisper Small en CPU…", 15000)
        self.temp = tempfile.TemporaryDirectory(dir=self.owner.workspace.root)
        output = Path(self.temp.name) / "text"
        proc = self.process = QProcess(self)
        proc.setWorkingDirectory(str(runtime()))

        def finish(code):
            if self.process is not proc:
                return
            text = ""
            try:
                if code == 0:
                    text = output.with_suffix(".txt").read_text(encoding="utf-8").strip()
            except (OSError, UnicodeError):
                pass
            if self.settings.get("dictation_cleanup", True):
                text = clean_transcript(text)
            self.reset()
            if text:
                self.ready.emit(text, send)
            elif code != -2:
                self.owner.statusBar().showMessage("Whisper no pudo transcribir el audio.", 5000)
        proc.finished.connect(lambda code, status: finish(code if status == QProcess.ExitStatus.NormalExit else -2))
        proc.errorOccurred.connect(lambda err: finish(-1) if err == QProcess.ProcessError.FailedToStart else None)
        proc.start(str(runtime() / "whisper-cli.exe"), arguments(output, self.settings.get("dictation_language", "es")))
        proc.write(payload)
        proc.closeWriteChannel()

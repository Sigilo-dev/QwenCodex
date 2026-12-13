"""Local dictation. Microphone capture starts only on a button press."""
import io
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


def arguments(output):
    return ["-ng", "-t", "3", "-m", str(runtime() / "tiny.bin"), "-nt", "-np",
            "-otxt", "-of", str(output), "-l", "auto", "-f", "-"]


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
        if self.owner._busy():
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
        if not device.isFormatSupported(fmt) or not (runtime() / "whisper-cli.exe").is_file():
            QMessageBox.warning(self.owner, "Whisper", "Comprueba el micrófono PCM y la instalación de Whisper.")
            return
        self.source = QAudioSource(device, fmt, self)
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
        if self.source.format().durationForBytes(len(self.audio)) >= 120_000_000:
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
            self.process.kill()
            self.process.waitForFinished(2000)
        self.reset()

    def reset(self):
        if self.temp:
            self.temp.cleanup()
            self.temp = None
        if self.process:
            self.process.deleteLater()
            self.process = None
        self.activeChanged.emit(False)

    def stop(self, send):
        if not self.source:
            return
        fmt = self.source.format()
        self.release()
        if fmt.durationForBytes(len(self.audio)) < 300000 or max(self.graph.levels) < .001:
            self.cancel()
            return
        payload = wav_bytes(self.audio, fmt.sampleRate(), fmt.channelCount())
        self.audio.clear()
        self.stop_button.setEnabled(False)
        self.submit.setEnabled(False)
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
            except OSError:
                pass
            self.reset()
            if text:
                self.ready.emit(text, send)
            elif code != -2:
                self.owner.statusBar().showMessage("Whisper no pudo transcribir el audio.", 5000)
        proc.finished.connect(lambda code, status: finish(code if status == QProcess.ExitStatus.NormalExit else -2))
        proc.errorOccurred.connect(lambda err: finish(-1) if err == QProcess.ProcessError.FailedToStart else None)
        proc.start(str(runtime() / "whisper-cli.exe"), arguments(output))
        proc.write(payload)
        proc.closeWriteChannel()

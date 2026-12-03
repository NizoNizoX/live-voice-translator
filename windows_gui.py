"""Live Voice Translator - Windows GUI (PyQt6).

Push-to-Talk: podrž Space (v okne alebo globálne) alebo tlačidlo MYSLI,
po pustení sa nahrávka prepíše (Groq Whisper), preloží (DeepSeek) a prehrá
zvoleným hlasom (Edge TTS) na zvolené výstupné zariadenie.

Spustenie:  runtime\\python.exe windows_gui.py   (alebo launch_gui.bat)
"""
from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

import numpy as np
import sounddevice as sd
from PyQt6.QtCore import QEvent, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QGridLayout, QGroupBox, QHBoxLayout,
    QLabel, QMainWindow, QMessageBox, QPushButton, QTextEdit, QVBoxLayout, QWidget,
)

sys.path.insert(0, str(Path(__file__).resolve().parent))

from core import devices as dev_mod                      # noqa: E402
from core import tts as tts_mod                          # noqa: E402
from core.pipeline import Result, VoicePipeline          # noqa: E402
from core.settings import (                              # noqa: E402
    LANGS, VOICES, load_config, load_env, save_config, voice_lang,
)

try:  # globálna skratka je voliteľná - bez knižnice appka funguje v okne
    import keyboard as _keyboard
except Exception:  # pragma: no cover
    _keyboard = None

APP_TITLE = "Live Voice Translator"
DARK = """
QWidget { background: #14161a; color: #e6e8ee; font-size: 13px; }
QGroupBox { border: 1px solid #2a2f3a; border-radius: 8px; margin-top: 14px; padding: 10px 10px 6px 10px; }
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; color: #8b94a7; font-weight: bold; }
QComboBox { background: #1d2129; border: 1px solid #323a47; border-radius: 6px; padding: 6px 8px; }
QComboBox:disabled { color: #6b7385; }
QComboBox QAbstractItemView { background: #1d2129; selection-background-color: #2b6cb0; }
QPushButton { background: #242a34; border: 1px solid #323a47; border-radius: 6px; padding: 8px 12px; }
QPushButton:hover { background: #2c3542; }
QPushButton:disabled { color: #5d6474; background: #1b1f26; }
QTextEdit { background: #0f1115; border: 1px solid #2a2f3a; border-radius: 8px; }
QCheckBox { padding: 2px; }
"""


class Recorder:
    """Drží jeden InputStream otvorený a zbiera bloky len počas PTT.

    Stream sa otvára dopredu, nie až pri stlačení Space: Bluetooth headset
    potrebuje pri otvorení 0,5-2 s na prechod do HFP režimu a prvý pokus
    by prišiel o začiatok vety (alebo by nezachytil nič).
    """

    def __init__(self) -> None:
        self.frames: list[np.ndarray] = []
        self.samplerate = 16000
        self.stream: sd.InputStream | None = None
        self.device_index: int | None = None
        self.capturing = False
        self.last_peak = 0.0
        self._lock = threading.Lock()

    def open(self, device_index: int) -> int:
        """Otvorí stream na zariadení (ak už beží na inom, prepne ho)."""
        if self.stream is not None and self.device_index == device_index:
            return self.samplerate
        self.close()

        info = sd.query_devices(device_index)
        candidates: list[int] = []
        for sr in (16000, int(info.get("default_samplerate") or 44100)):
            if sr not in candidates:
                candidates.append(sr)

        last_error: Exception | None = None
        for sr in candidates:
            try:
                stream = sd.InputStream(
                    device=device_index, channels=1, samplerate=sr,
                    dtype="float32", blocksize=0, callback=self._callback,
                )
                stream.start()
            except Exception as exc:  # zlé zariadenie, obsadené, nepodporovaná frekvencia
                last_error = exc
                continue
            self.stream = stream
            self.samplerate = sr
            self.device_index = device_index
            return sr
        raise RuntimeError(f"Mikrofón sa nedá otvoriť: {last_error}")

    def close(self) -> None:
        if self.stream is not None:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:
                pass
        self.stream = None
        self.device_index = None
        self.capturing = False

    def start_capture(self) -> None:
        with self._lock:
            self.frames = []
        self.last_peak = 0.0
        self.capturing = True

    def _callback(self, indata, frames, time_info, status) -> None:
        if not self.capturing:
            return
        block = indata.copy()
        with self._lock:
            self.frames.append(block)
        peak = float(np.max(np.abs(block))) if block.size else 0.0
        if peak > self.last_peak:
            self.last_peak = peak

    def stop_capture(self) -> tuple[np.ndarray, int]:
        self.capturing = False
        with self._lock:
            frames, self.frames = self.frames, []
        if not frames:
            return np.zeros(0, dtype=np.float32), self.samplerate
        return np.concatenate(frames, axis=0).reshape(-1), self.samplerate


class MainWindow(QMainWindow):
    sig_status = pyqtSignal(str, str)          # text, farba
    sig_log = pyqtSignal(str, str)             # text, farba
    sig_event = pyqtSignal(str, str)           # stage, text (z pipeline)
    sig_result = pyqtSignal(object)            # Result
    sig_ptt = pyqtSignal(str)                  # "down" / "up" z globálnej skratky

    def __init__(self) -> None:
        super().__init__()
        load_env()
        self.cfg = load_config()
        self.recorder = Recorder()
        self.pipeline = VoicePipeline()
        self.state = "idle"          # idle | recording | busy
        self._rec_started = 0.0
        self._hotkey_on = False

        self.setWindowTitle(APP_TITLE)
        self.setStyleSheet(DARK)
        self.resize(940, 640)
        self._build_ui()
        self._wire_signals()
        QApplication.instance().installEventFilter(self)
        self.refresh_devices(keep=True)
        self._restore_prefs()
        self.log("Pripravené. Podrž Space alebo tlačidlo MYSLI a hovor.", "#7dd3a0")

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.setInterval(100)

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        root = QWidget()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(16, 14, 16, 14)
        outer.setSpacing(12)

        title = QLabel(f"<b>{APP_TITLE}</b> &nbsp;·&nbsp; SK ⇄ EN/DE/CS &nbsp;·&nbsp; Push-to-Talk")
        title.setStyleSheet("font-size: 16px; color: #e6e8ee;")
        outer.addWidget(title)

        body = QHBoxLayout()
        body.setSpacing(14)
        outer.addLayout(body, 1)

        left = QVBoxLayout()
        left.setSpacing(12)

        # --- zariadenia
        box_dev = QGroupBox("Audio")
        grid = QGridLayout(box_dev)
        grid.setContentsMargins(10, 14, 14, 10)
        grid.setVerticalSpacing(8)
        grid.addWidget(QLabel("Vstup (mikrofón / kábel):"), 0, 0)
        self.in_combo = QComboBox()
        self.in_combo.setMinimumWidth(330)
        grid.addWidget(self.in_combo, 0, 1)
        grid.addWidget(QLabel("Výstup (slúchadlá / kábel do Teams):"), 1, 0)
        self.out_combo = QComboBox()
        grid.addWidget(self.out_combo, 1, 1)
        self.refresh_btn = QPushButton("Obnoviť zariadenia")
        grid.addWidget(self.refresh_btn, 2, 1, alignment=Qt.AlignmentFlag.AlignRight)
        left.addWidget(box_dev)

        # --- jazyk a hlas
        box_lang = QGroupBox("Preklad")
        form = QGridLayout(box_lang)
        form.setContentsMargins(10, 14, 14, 10)
        form.setVerticalSpacing(8)
        form.addWidget(QLabel("Zdrojový jazyk:"), 0, 0)
        self.src_combo = QComboBox()
        for code in ("sk", "en", "de", "cs"):
            self.src_combo.addItem(f"{LANGS[code]} ({code})", code)
        form.addWidget(self.src_combo, 0, 1)
        form.addWidget(QLabel("Cieľový hlas:"), 1, 0)
        self.voice_combo = QComboBox()
        for code in ("en", "sk", "de", "cs"):
            for voice_id, label in VOICES[code]:
                self.voice_combo.addItem(f"{label}  ·  {voice_lang(voice_id)}", voice_id)
        form.addWidget(self.voice_combo, 1, 1)
        self.bypass_chk = QCheckBox("Bypass – prehrať pôvodný zvuk bez prekladu")
        form.addWidget(self.bypass_chk, 2, 0, 1, 2)
        left.addWidget(box_lang)

        # --- PTT
        box_ptt = QGroupBox("Push-to-Talk")
        ptt = QVBoxLayout(box_ptt)
        self.ptt_btn = QPushButton("MYSLI  (drž Space)")
        self.ptt_btn.setMinimumHeight(96)
        self.ptt_btn.setStyleSheet(
            "QPushButton { background:#10b981; color:#06231a; font-size:17px; font-weight:bold;"
            " border:none; border-radius:12px; }"
            "QPushButton:pressed { background:#0a8f66; }"
            "QPushButton:disabled { background:#1c3b31; color:#4b6b60; }"
        )
        ptt.addWidget(self.ptt_btn)
        self.status_lbl = QLabel("Pripravené")
        self.status_lbl.setWordWrap(True)
        self.status_lbl.setStyleSheet("color:#8ab4f8; font-weight:bold;")
        ptt.addWidget(self.status_lbl)
        self.hotkey_chk = QCheckBox("Globálna skratka – Space funguje aj mimo tohto okna")
        if _keyboard is None:
            self.hotkey_chk.setEnabled(False)
            self.hotkey_chk.setText("Globálna skratka – chýba knižnica 'keyboard'")
        ptt.addWidget(self.hotkey_chk)
        left.addWidget(box_ptt)

        self.test_btn = QPushButton("Test výstupu (krátka veta vybraným hlasom)")
        left.addWidget(self.test_btn)
        left.addStretch(1)

        # --- log
        left_w = QWidget()
        left_w.setLayout(left)
        left_w.setFixedWidth(560)
        body.addWidget(left_w, 0)

        right = QVBoxLayout()
        right.setSpacing(6)
        body.addLayout(right, 1)
        head = QHBoxLayout()
        head.addWidget(QLabel("<b>Prepis a preklad</b>"))
        self.clear_btn = QPushButton("Vymazať")
        self.clear_btn.setFixedWidth(90)
        head.addWidget(self.clear_btn, alignment=Qt.AlignmentFlag.AlignRight)
        right.addLayout(head)
        self.log_box = QTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setFont(QFont("Consolas", 10))
        self.log_box.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
        right.addWidget(self.log_box, 1)

    def _wire_signals(self) -> None:
        self.sig_status.connect(self._on_status)
        self.sig_log.connect(self.log)
        self.sig_event.connect(self._on_event)
        self.sig_result.connect(self._on_result)
        self.sig_ptt.connect(self._on_ptt_signal)

        self.ptt_btn.pressed.connect(self.start_recording)
        self.ptt_btn.released.connect(self.stop_recording)
        self.refresh_btn.clicked.connect(lambda: self.refresh_devices(keep=False))
        self.clear_btn.clicked.connect(self.log_box.clear)
        self.test_btn.clicked.connect(self.test_output)
        self.hotkey_chk.toggled.connect(self._toggle_hotkey)
        self.bypass_chk.toggled.connect(self._save_prefs)
        self.in_combo.currentIndexChanged.connect(self._input_changed)
        self.out_combo.currentIndexChanged.connect(self._save_prefs)
        self.src_combo.currentIndexChanged.connect(self._save_prefs)
        self.voice_combo.currentIndexChanged.connect(self._save_prefs)

    # ------------------------------------------------------- nastavenia
    def refresh_devices(self, keep: bool = True) -> None:
        cur_in = self.in_combo.currentData()
        cur_out = self.out_combo.currentData()
        self.in_combo.blockSignals(True)
        self.out_combo.blockSignals(True)
        self.in_combo.clear()
        self.out_combo.clear()

        for dev in dev_mod.inputs():
            self.in_combo.addItem(dev.label(), (dev.name, dev.hostapi))
        for dev in dev_mod.outputs():
            self.out_combo.addItem(dev.label(), (dev.name, dev.hostapi))

        target_in = cur_in if keep and cur_in else (self.cfg["input_name"], self.cfg["input_hostapi"])
        target_out = cur_out if keep and cur_out else (self.cfg["output_name"], self.cfg["output_hostapi"])
        self._select_device(self.in_combo, dev_mod.inputs(), *target_in)
        self._select_device(self.out_combo, dev_mod.outputs(), *target_out)
        self.in_combo.blockSignals(False)
        self.out_combo.blockSignals(False)
        if not keep:
            self.log(f"Zariadenia obnovené: {self.in_combo.count()} vstupov, "
                     f"{self.out_combo.count()} výstupov.", "#8ab4f8")

    @staticmethod
    def _select_device(combo: QComboBox, available, name: str, hostapi: str) -> None:
        chosen = dev_mod.pick(available, name, hostapi)
        if chosen is None:
            return
        for i in range(combo.count()):
            if combo.itemData(i) == (chosen.name, chosen.hostapi):
                combo.setCurrentIndex(i)
                return

    def _restore_prefs(self) -> None:
        idx = self.src_combo.findData(self.cfg["src_lang"])
        if idx >= 0:
            self.src_combo.setCurrentIndex(idx)
        idx = self.voice_combo.findData(self.cfg["tgt_voice"])
        if idx >= 0:
            self.voice_combo.setCurrentIndex(idx)
        self.bypass_chk.setChecked(bool(self.cfg["bypass"]))
        if self.cfg.get("global_hotkey") and _keyboard is not None:
            self.hotkey_chk.setChecked(True)

    def _save_prefs(self) -> None:
        in_data = self.in_combo.currentData() or ("", "")
        out_data = self.out_combo.currentData() or ("", "")
        self.cfg.update({
            "input_name": in_data[0], "input_hostapi": in_data[1],
            "output_name": out_data[0], "output_hostapi": out_data[1],
            "src_lang": self.src_combo.currentData() or "sk",
            "tgt_voice": self.voice_combo.currentData() or "en-US-AriaNeural",
            "bypass": self.bypass_chk.isChecked(),
            "global_hotkey": self.hotkey_chk.isChecked(),
        })
        save_config(self.cfg)

    def _toggle_hotkey(self, on: bool) -> None:
        self._hotkey_on = bool(on and _keyboard is not None)
        try:
            if self._hotkey_on:
                _keyboard.on_press_key("space", lambda e: self.sig_ptt.emit("down"), suppress=False)
                _keyboard.on_release_key("space", lambda e: self.sig_ptt.emit("up"))
                self.log("Globálna skratka Space zapnutá (funguje aj v Teams).", "#8ab4f8")
            else:
                _keyboard.unhook_all()
                self.log("Globálna skratka vypnutá (PTT len v tomto okne).", "#8ab4f8")
        except Exception as exc:
            self.log(f"Globálnu skratku nejde zapnúť: {exc}", "#f4776b")
            self._hotkey_on = False
        self._save_prefs()

    # ------------------------------------------------------------- PTT
    def _on_ptt_signal(self, kind: str) -> None:
        if kind == "down":
            self.start_recording()
        else:
            self.stop_recording()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
            self.start_recording()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
            self.stop_recording()
            return
        super().keyReleaseEvent(event)

    def eventFilter(self, obj, event) -> bool:
        """Space ako PTT aj vtedy, keď má fokus combo box alebo tlačidlo.

        Bez tohto by Space otváral rozbaľovač combo boxu a nahrávanie by
        nespustilo - presne to sa deje pri bežnom keyPressEvent.
        """
        etype = event.type()
        if etype in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
                if QApplication.activePopupWidget() is None:
                    if etype == QEvent.Type.KeyPress:
                        self.start_recording()
                    else:
                        self.stop_recording()
                    return True
        return super().eventFilter(obj, event)

    def start_recording(self) -> None:
        if self.state == "recording":
            return
        if self.state == "busy":
            self.sig_status.emit("⏳ Predchádzajúca veta sa ešte spracúva…", "#f5b455")
            return
        in_data = self.in_combo.currentData()
        chosen = dev_mod.pick(dev_mod.inputs(), *in_data) if in_data else None
        if chosen is None:
            self.log("Nie je vybraný žiadny vstupný mikrofón.", "#f4776b")
            return
        try:
            sr = self.recorder.open(chosen.index)
        except RuntimeError as exc:
            self.log(str(exc), "#f4776b")
            self.sig_status.emit("Mikrofón sa nedá otvoriť", "#f4776b")
            return
        self.recorder.start_capture()

        self.state = "recording"
        self._rec_started = time.perf_counter()
        self.ptt_btn.setText("● NAHRÁVAM…  (pusti Space)")
        self.ptt_btn.setStyleSheet(
            "QPushButton { background:#e5484d; color:#fff; font-size:17px; font-weight:bold;"
            " border:none; border-radius:12px; }"
        )
        self.timer.start()
        self.sig_status.emit(f"● Nahrávam — {chosen.name} @ {sr} Hz", "#f4776b")

    def stop_recording(self) -> None:
        if self.state != "recording":
            return
        self.timer.stop()
        self.state = "busy"
        audio, sr = self.recorder.stop_capture()
        self._reset_ptt_button()
        dur = len(audio) / float(sr) if sr else 0.0
        if dur < 0.25:
            self.state = "idle"
            self.sig_status.emit("Príliš krátke – nič sa neposiela.", "#f5b455")
            return
        out_data = self.out_combo.currentData()
        out_dev = dev_mod.pick(dev_mod.outputs(), *out_data) if out_data else None
        out_idx = out_dev.index if out_dev else None
        self.sig_status.emit(f"⏳ Spracúvam {dur:.1f} s zvuku…", "#f5b455")
        self.log(f"● Nahrávka {dur:.1f} s → výstup: {out_dev.name if out_dev else 'default'}", "#8b94a7")
        threading.Thread(
            target=self._work, args=(audio, sr, out_idx), daemon=True
        ).start()

    def _work(self, audio: np.ndarray, sr: int, out_idx: int | None) -> None:
        try:
            result = self.pipeline.process(
                audio, sr,
                src_lang=self.src_combo.currentData() or "sk",
                voice=self.voice_combo.currentData() or "en-US-AriaNeural",
                out_device=out_idx,
                bypass=self.bypass_chk.isChecked(),
                emit=lambda stage, text: self.sig_event.emit(stage, text),
            )
        except Exception as exc:  # nikdy nenechať pipeline zhodiť vlákno ticho
            result = Result()
            result.warnings.append(f"Neočakávaná chyba: {exc}")
        self.sig_result.emit(result)

    def _reset_ptt_button(self) -> None:
        self.ptt_btn.setText("MYSLI  (drž Space)")
        self.ptt_btn.setStyleSheet(
            "QPushButton { background:#10b981; color:#06231a; font-size:17px; font-weight:bold;"
            " border:none; border-radius:12px; }"
            "QPushButton:pressed { background:#0a8f66; }"
        )

    def _tick(self) -> None:
        if self.state == "recording":
            elapsed = time.perf_counter() - self._rec_started
            level = self.recorder.last_peak
            bars = min(10, int(level * 30))
            meter = "█" * bars + "·" * (10 - bars)
            hint = "  (ticho – skontroluj mikrofón)" if elapsed > 1.0 and level < 0.002 else ""
            self.sig_status.emit(f"● Nahrávam… {elapsed:.1f} s   {meter}{hint}", "#f4776b")

    def _input_changed(self) -> None:
        """Po zmene vstupu zavrie starý stream, aby sa otvoril nový."""
        if self.state != "recording":
            self.recorder.close()
        self._save_prefs()

    def _suggest_input_alternatives(self) -> None:
        """Keď vstup dáva ticho, ponúkni ten istý mikrofón cez iné host API."""
        data = self.in_combo.currentData()
        if not data:
            return
        name, hostapi = data
        alts = dev_mod.alternatives(dev_mod.inputs(), name, hostapi)
        if alts:
            self.log("Ticho z tohto vstupu – skús to isté zariadenie cez: "
                     + ", ".join(d.hostapi for d in alts), "#f5b455")

    # ---------------------------------------------------------- výsledok
    def _on_event(self, stage: str, text: str) -> None:
        if stage == "stt":
            self.log(text, "#7dd3a0" if text.startswith("[") else "#8b94a7")
        elif stage == "mt":
            self.log(text, "#8ab4f8" if text.startswith("[") else "#8b94a7")
        elif stage == "tts":
            self.log(text, "#8b94a7")
        elif stage in ("warn", "error"):
            self.log(text, "#f5b455" if stage == "warn" else "#f4776b")
        else:
            self.log(text, "#6b7385")

    def _on_result(self, result: Result) -> None:
        self.state = "idle"
        if result.warnings and not result.translation and not result.bypassed:
            if any("ticho" in w.lower() for w in result.warnings):
                self._suggest_input_alternatives()
            self.sig_status.emit(result.warnings[-1][:120], "#f5b455")
            return
        if result.bypassed:
            self.sig_status.emit("Bypass prehraný – pripravený na ďalšiu vetu.", "#7dd3a0")
            return
        timing = (f"STT {result.t_stt:.2f}s · MT {result.t_mt:.2f}s · "
                  f"TTS+play {result.t_tts:.2f}s")
        self.log(f"✔ hotovo ({timing})", "#6b7385")
        self.sig_status.emit(f"✔ Preložené a prehrané · {timing}", "#7dd3a0")

    def _on_status(self, text: str, color: str) -> None:
        self.status_lbl.setText(text)
        self.status_lbl.setStyleSheet(f"color:{color}; font-weight:bold;")

    def log(self, text: str, color: str = "#e6e8ee") -> None:
        stamp = time.strftime("%H:%M:%S")
        safe = (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
        self.log_box.append(f'<span style="color:#5d6474">{stamp}</span> '
                            f'<span style="color:{color}">{safe}</span>')

    # ------------------------------------------------------------- test
    def test_output(self) -> None:
        voice = self.voice_combo.currentData() or "en-US-AriaNeural"
        out_data = self.out_combo.currentData()
        out_dev = dev_mod.pick(dev_mod.outputs(), *out_data) if out_data else None
        out_idx = out_dev.index if out_dev else None
        lang = voice_lang(voice)
        sentence = {
            "sk": "Test výstupu. Toto je hlas, ktorý pôjde do hovoru.",
            "en": "Output test. This is the voice that will go into the call.",
            "de": "Ausgabetest. Das ist die Stimme für das Gespräch.",
            "cs": "Test výstupu. Toto je hlas, ktorý půjde do hovoru.",
        }.get(lang, "Output test.")
        self.log(f"Test hlasu {voice} → {out_dev.name if out_dev else 'default'}", "#8b94a7")

        def run() -> None:
            try:
                samples, sr = tts_mod.speak(sentence, voice, out_idx, gain=0.9)
                self.sig_log.emit(f"Test OK ({len(samples) / sr:.1f} s zvuku)", "#7dd3a0")
                self.sig_status.emit("✔ Test výstupu prehraný", "#7dd3a0")
            except Exception as exc:
                self.sig_log.emit(f"Test zlyhal: {exc}", "#f4776b")

        threading.Thread(target=run, daemon=True).start()

    def closeEvent(self, event) -> None:
        self._save_prefs()
        try:
            if _keyboard is not None:
                _keyboard.unhook_all()
        except Exception:
            pass
        try:
            self.recorder.close()
        except Exception:
            pass
        event.accept()


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_TITLE)
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

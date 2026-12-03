"""Live Voice Translator - Windows GUI (PyQt6).

Push-to-Talk: podrž Space (v okne alebo globálne) alebo tlačidlo MYSLI,
po pustení sa nahrávka prepíše (Groq Whisper), preloží (DeepSeek) a prehrá
zvoleným hlasom (Edge TTS) na zvolené výstupné zariadenie.

Spustenie:  runtime\\python.exe windows_gui.py   (alebo launch_gui.bat)
"""
from __future__ import annotations

import sys
import queue
import threading
import time
from pathlib import Path

import numpy as np
import sounddevice as sd
from PyQt6.QtCore import QEvent, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QGridLayout, QGroupBox, QHBoxLayout,
    QLabel, QMainWindow, QMessageBox, QPushButton, QStackedWidget, QTextEdit,
    QVBoxLayout, QWidget,
)

sys.path.insert(0, str(Path(__file__).resolve().parent))

from core import devices as dev_mod                      # noqa: E402
from core import tts as tts_mod                          # noqa: E402
from core.listen import Listener, Utterance              # noqa: E402
from core.pipeline import Result, VoicePipeline          # noqa: E402
from core.settings import (                              # noqa: E402
    LANGS, LISTEN_PRESETS, VOICES, load_config, load_env, save_config, voice_lang,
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
    sig_level = pyqtSignal(float, str)         # úroveň vstupu, stav pri počúvaní
    sig_listen_result = pyqtSignal(object)     # Result z režimu počúvania
    sig_talk_result = pyqtSignal(object)       # Result z hovorenia do hovoru

    def __init__(self) -> None:
        super().__init__()
        load_env()
        self.cfg = load_config()
        self.recorder = Recorder()
        self.pipeline = VoicePipeline()
        self.state = "idle"          # idle | recording | busy
        self._rec_started = 0.0
        self._hotkey_on = False
        self.listener: Listener | None = None
        self.listen_thread: threading.Thread | None = None
        self._listen_worker: threading.Thread | None = None
        self.listen_queue: queue.Queue = queue.Queue(maxsize=6)
        self._listen_out_idx: int | None = None
        self._listen_lang = "en"
        self._listen_voice = "sk-SK-LukasNeural"
        self._listen_echo_risk = False
        self._talking = False
        self._talk_started = 0.0

        self.setWindowTitle(APP_TITLE)
        self.setStyleSheet(DARK)
        self.resize(940, 640)
        self._build_ui()
        self._wire_signals()
        QApplication.instance().installEventFilter(self)
        self.refresh_devices(keep=True)
        self._restore_prefs()
        self.log("Pripravené. PTT: drž Space. Počúvanie: prepni režim a daj Začať počúvať.", "#7dd3a0")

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

        title = QLabel(f"<b>{APP_TITLE}</b> &nbsp;·&nbsp; SK ⇄ EN/DE/CS "
                       f"&nbsp;·&nbsp; PTT + počúvanie hovoru")
        title.setStyleSheet("font-size: 16px; color: #e6e8ee;")
        outer.addWidget(title)

        body = QHBoxLayout()
        body.setSpacing(14)
        outer.addLayout(body, 1)

        left = QVBoxLayout()
        left.setSpacing(12)

        # --- prepínač režimu: dva smery prekladu
        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("Režim:"))
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Hovorím ja → do hovoru (SK→EN), PTT", "ptt")
        self.mode_combo.addItem("Počúvam hovor → do slúchadiel (EN→SK)", "listen")
        mode_row.addWidget(self.mode_combo, 1)
        left.addLayout(mode_row)

        self.stack = QStackedWidget()
        left.addWidget(self.stack, 1)

        # ===================== stránka 1: Push-to-Talk (ja hovorím)
        page_ptt = QWidget()
        l1 = QVBoxLayout(page_ptt)
        l1.setContentsMargins(0, 0, 0, 0)
        l1.setSpacing(12)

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
        l1.addWidget(box_dev)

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
        l1.addWidget(box_lang)

        box_ptt = QGroupBox("Push-to-Talk")
        ptt = QVBoxLayout(box_ptt)
        self.ptt_btn = QPushButton("MYSLI  (drž Space)")
        self.ptt_btn.setMinimumHeight(88)
        self.ptt_btn.setStyleSheet(
            "QPushButton { background:#10b981; color:#06231a; font-size:17px; font-weight:bold;"
            " border:none; border-radius:12px; }"
            "QPushButton:pressed { background:#0a8f66; }"
            "QPushButton:disabled { background:#1c3b31; color:#4b6b60; }"
        )
        ptt.addWidget(self.ptt_btn)
        self.hotkey_chk = QCheckBox("Globálna skratka – Space funguje aj mimo tohto okna")
        if _keyboard is None:
            self.hotkey_chk.setEnabled(False)
            self.hotkey_chk.setText("Globálna skratka – chýba knižnica 'keyboard'")
        ptt.addWidget(self.hotkey_chk)
        l1.addWidget(box_ptt)

        self.test_btn = QPushButton("Test výstupu (krátka veta vybraným hlasom)")
        l1.addWidget(self.test_btn)
        l1.addStretch(1)
        self.stack.addWidget(page_ptt)

        # ===================== stránka 2: počúvanie hovoru (protistrana hovorí)
        page_listen = QWidget()
        l2 = QVBoxLayout(page_listen)
        l2.setContentsMargins(0, 0, 0, 0)
        l2.setSpacing(12)

        box_cap = QGroupBox("Zvuk hovoru")
        g2 = QGridLayout(box_cap)
        g2.setContentsMargins(10, 14, 14, 10)
        g2.setVerticalSpacing(8)
        g2.addWidget(QLabel("Počúvať tento vstup:"), 0, 0)
        self.listen_in_combo = QComboBox()
        self.listen_in_combo.setMinimumWidth(330)
        g2.addWidget(self.listen_in_combo, 0, 1)
        g2.addWidget(QLabel("Prehrávať mne do:"), 1, 0)
        self.listen_out_combo = QComboBox()
        g2.addWidget(self.listen_out_combo, 1, 1)
        self.listen_refresh_btn = QPushButton("Obnoviť zariadenia")
        g2.addWidget(self.listen_refresh_btn, 2, 1, alignment=Qt.AlignmentFlag.AlignRight)
        l2.addWidget(box_cap)

        box_tr = QGroupBox("Preklad pre mňa")
        f2 = QGridLayout(box_tr)
        f2.setContentsMargins(10, 14, 14, 10)
        f2.setVerticalSpacing(8)
        f2.addWidget(QLabel("Jazyk hovoru:"), 0, 0)
        self.listen_lang_combo = QComboBox()
        for code in ("en", "de", "cs", "sk"):
            self.listen_lang_combo.addItem(f"{LANGS[code]} ({code})", code)
        f2.addWidget(self.listen_lang_combo, 0, 1)
        f2.addWidget(QLabel("Hlas, ktorý počúvaš:"), 1, 0)
        self.listen_voice_combo = QComboBox()
        for code in ("sk", "de", "cs", "en"):
            for voice_id, label in VOICES[code]:
                self.listen_voice_combo.addItem(f"{label}  ·  {voice_lang(voice_id)}", voice_id)
        f2.addWidget(self.listen_voice_combo, 1, 1)
        f2.addWidget(QLabel("Dĺžka viet:"), 2, 0)
        self.listen_preset_combo = QComboBox()
        self.listen_preset_combo.addItem("Rýchlo – kratšie vety, skorší preklad", "fast")
        self.listen_preset_combo.addItem("Vyvážene", "balanced")
        self.listen_preset_combo.addItem("Kľudne – dlhšie vety, plynulejšie", "calm")
        f2.addWidget(self.listen_preset_combo, 2, 1)
        l2.addWidget(box_tr)

        box_talk = QGroupBox("Hovoriť do hovoru (PTT)")
        f3 = QGridLayout(box_talk)
        f3.setContentsMargins(10, 14, 14, 10)
        f3.setVerticalSpacing(8)
        f3.addWidget(QLabel("Mikrofón:"), 0, 0)
        self.talk_mic_combo = QComboBox()
        f3.addWidget(self.talk_mic_combo, 0, 1)
        f3.addWidget(QLabel("Poslať do:"), 1, 0)
        self.talk_out_combo = QComboBox()
        f3.addWidget(self.talk_out_combo, 1, 1)
        f3.addWidget(QLabel("Hlas do hovoru:"), 2, 0)
        self.talk_voice_combo = QComboBox()
        for code in ("en", "sk", "de", "cs"):
            for voice_id, label in VOICES[code]:
                self.talk_voice_combo.addItem(f"{label}  ·  {voice_lang(voice_id)}", voice_id)
        f3.addWidget(self.talk_voice_combo, 2, 1)
        self.talk_btn = QPushButton("🎤  DRŽ A HOVOR  (pošle sa do hovoru)")
        self.talk_btn.setMinimumHeight(64)
        self.talk_btn.setStyleSheet(
            "QPushButton { background:#10b981; color:#06231a; font-size:15px; font-weight:bold;"
            " border:none; border-radius:10px; }"
            "QPushButton:pressed { background:#0a8f66; }")
        f3.addWidget(self.talk_btn, 3, 0, 1, 2)
        self.talk_status = QLabel("Počúvanie beží, tlačidlo je nezávislé.")
        self.talk_status.setWordWrap(True)
        self.talk_status.setStyleSheet("color:#8b94a7;")
        f3.addWidget(self.talk_status, 4, 0, 1, 2)
        l2.addWidget(box_talk)

        box_run = QGroupBox("Priebežné počúvanie")
        run = QVBoxLayout(box_run)
        self.listen_btn = QPushButton("▶  Začať počúvať")
        self.listen_btn.setMinimumHeight(78)
        self.listen_btn.setStyleSheet(
            "QPushButton { background:#2563eb; color:#fff; font-size:16px; font-weight:bold;"
            " border:none; border-radius:12px; }"
            "QPushButton:hover { background:#1d4fd7; }"
        )
        run.addWidget(self.listen_btn)
        self.listen_level = QLabel("Zastavené")
        self.listen_level.setWordWrap(True)
        self.listen_level.setStyleSheet("color:#8b94a7;")
        run.addWidget(self.listen_level)
        l2.addWidget(box_run)
        l2.addStretch(1)
        self.stack.addWidget(page_listen)

        # --- spoločný stav
        self.status_lbl = QLabel("Pripravené")
        self.status_lbl.setWordWrap(True)
        self.status_lbl.setStyleSheet("color:#8ab4f8; font-weight:bold;")
        left.addWidget(self.status_lbl)
        left.addStretch(0)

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

        # režim počúvania hovoru
        self.sig_level.connect(self._on_level)
        self.sig_listen_result.connect(self._on_listen_result)
        self.sig_talk_result.connect(self._on_talk_result)
        self.mode_combo.currentIndexChanged.connect(self._apply_mode)
        self.listen_btn.clicked.connect(self._toggle_listening)
        self.listen_refresh_btn.clicked.connect(lambda: self.refresh_devices(keep=False))
        self.listen_in_combo.currentIndexChanged.connect(self._save_prefs)
        self.listen_out_combo.currentIndexChanged.connect(self._save_prefs)
        self.listen_lang_combo.currentIndexChanged.connect(self._save_prefs)
        self.listen_voice_combo.currentIndexChanged.connect(self._save_prefs)
        self.listen_preset_combo.currentIndexChanged.connect(self._listen_preset_changed)
        self.talk_btn.pressed.connect(self.start_talk)
        self.talk_btn.released.connect(self.stop_talk)
        self.talk_mic_combo.currentIndexChanged.connect(self._save_prefs)
        self.talk_out_combo.currentIndexChanged.connect(self._save_prefs)
        self.talk_voice_combo.currentIndexChanged.connect(self._save_prefs)

    # ------------------------------------------------------- nastavenia
    def refresh_devices(self, keep: bool = True) -> None:
        cur_in = self.in_combo.currentData()
        cur_out = self.out_combo.currentData()
        cur_lin = self.listen_in_combo.currentData()
        cur_lout = self.listen_out_combo.currentData()
        for combo in (self.in_combo, self.out_combo, self.listen_in_combo, self.listen_out_combo):
            combo.blockSignals(True)
            combo.clear()

        for dev in dev_mod.inputs():
            self.in_combo.addItem(dev.label(), (dev.name, dev.hostapi))
            self.listen_in_combo.addItem(dev.label(), (dev.name, dev.hostapi))
            self.talk_mic_combo.addItem(dev.label(), (dev.name, dev.hostapi))
        for dev in dev_mod.outputs():
            self.out_combo.addItem(dev.label(), (dev.name, dev.hostapi))
            self.listen_out_combo.addItem(dev.label(), (dev.name, dev.hostapi))
            self.talk_out_combo.addItem(dev.label(), (dev.name, dev.hostapi))

        target_in = cur_in if keep and cur_in else (self.cfg["input_name"], self.cfg["input_hostapi"])
        target_out = cur_out if keep and cur_out else (self.cfg["output_name"], self.cfg["output_hostapi"])
        self._select_device(self.in_combo, dev_mod.inputs(), *target_in)
        self._select_device(self.out_combo, dev_mod.outputs(), *target_out)

        # počúvanie hovoru: default je Stereo Mix / CABLE Output a slúchadlá
        lin = cur_lin if keep and cur_lin else (self.cfg["listen_input_name"],
                                                self.cfg["listen_input_hostapi"])
        lout = cur_lout if keep and cur_lout else self._default_listen_out()
        self._select_device(self.listen_in_combo, dev_mod.inputs(), *lin,
                            prefer=("stereo mix", "cable output", "loopback"))
        self._select_device(self.listen_out_combo, dev_mod.outputs(), *lout,
                            prefer=("headphones", "headset", "slúchadlá"))
        # hovorenie do hovoru: mikrofón headsetu, výstup do kábla
        self._select_device(self.talk_mic_combo, dev_mod.inputs(),
                            self.cfg.get("talk_mic_name", ""), self.cfg.get("talk_mic_hostapi", ""),
                            prefer=("headset", "microphone", "mikrofón"))
        self._select_device(self.talk_out_combo, dev_mod.outputs(),
                            self.cfg.get("talk_out_name", ""), self.cfg.get("talk_out_hostapi", ""),
                            prefer=("cable input", "cable"))

        for combo in (self.in_combo, self.out_combo, self.listen_in_combo, self.listen_out_combo):
            combo.blockSignals(False)
        if not keep:
            self.log(f"Zariadenia obnovené: {self.in_combo.count()} vstupov, "
                     f"{self.out_combo.count()} výstupov.", "#8ab4f8")

    def _default_listen_out(self) -> tuple[str, str]:
        for d in dev_mod.outputs():
            if "headphone" in d.name.lower() or "headset" in d.name.lower():
                return (d.name, d.hostapi)
        return ("", "")

    @staticmethod
    def _select_device(combo: QComboBox, available, name: str, hostapi: str,
                       prefer: tuple[str, ...] = ()) -> None:
        chosen = dev_mod.find(available, name, hostapi) if name else None
        if chosen is None and prefer:
            for needle in prefer:
                for dev in available:
                    if needle in dev.name.lower():
                        chosen = dev
                        break
                if chosen:
                    break
        if chosen is None:
            chosen = dev_mod.pick(available, "", "")
        if chosen is None:
            return
        for i in range(combo.count()):
            if combo.itemData(i) == (chosen.name, chosen.hostapi):
                combo.setCurrentIndex(i)
                return

    def _restore_prefs(self) -> None:
        # režim nastav ako prvý: ostatné prepínače pri obnove volajú _save_prefs
        # a ten by inak zapísal ešte starý režim
        idx = self.mode_combo.findData(self.cfg.get("mode", "ptt"))
        if idx >= 0:
            self.mode_combo.blockSignals(True)
            self.mode_combo.setCurrentIndex(idx)
            self.mode_combo.blockSignals(False)
        self._apply_mode(save=False)

        idx = self.src_combo.findData(self.cfg["src_lang"])
        if idx >= 0:
            self.src_combo.setCurrentIndex(idx)
        idx = self.voice_combo.findData(self.cfg["tgt_voice"])
        if idx >= 0:
            self.voice_combo.setCurrentIndex(idx)
        self.bypass_chk.setChecked(bool(self.cfg["bypass"]))
        if self.cfg.get("global_hotkey") and _keyboard is not None:
            self.hotkey_chk.setChecked(True)

        idx = self.listen_lang_combo.findData(self.cfg.get("listen_lang", "en"))
        if idx >= 0:
            self.listen_lang_combo.setCurrentIndex(idx)
        idx = self.listen_voice_combo.findData(self.cfg.get("listen_voice", "sk-SK-LukasNeural"))
        if idx >= 0:
            self.listen_voice_combo.setCurrentIndex(idx)
        idx = self.listen_preset_combo.findData(self.cfg.get("listen_preset", "fast"))
        if idx >= 0:
            self.listen_preset_combo.setCurrentIndex(idx)
        idx = self.talk_voice_combo.findData(self.cfg.get("talk_voice", "en-US-AndrewNeural"))
        if idx >= 0:
            self.talk_voice_combo.setCurrentIndex(idx)

    def _save_prefs(self) -> None:
        in_data = self.in_combo.currentData() or ("", "")
        out_data = self.out_combo.currentData() or ("", "")
        lin_data = self.listen_in_combo.currentData() or ("", "")
        lout_data = self.listen_out_combo.currentData() or ("", "")
        self.cfg.update({
            "input_name": in_data[0], "input_hostapi": in_data[1],
            "output_name": out_data[0], "output_hostapi": out_data[1],
            "src_lang": self.src_combo.currentData() or "sk",
            "tgt_voice": self.voice_combo.currentData() or "en-US-AriaNeural",
            "bypass": self.bypass_chk.isChecked(),
            "global_hotkey": self.hotkey_chk.isChecked(),
            "mode": self.mode_combo.currentData() or "ptt",
            "listen_input_name": lin_data[0], "listen_input_hostapi": lin_data[1],
            "listen_lang": self.listen_lang_combo.currentData() or "en",
            "listen_voice": self.listen_voice_combo.currentData() or "sk-SK-LukasNeural",
            "listen_preset": self.listen_preset_combo.currentData() or "fast",
            "talk_mic_name": (self.talk_mic_combo.currentData() or ("", ""))[0],
            "talk_mic_hostapi": (self.talk_mic_combo.currentData() or ("", ""))[1],
            "talk_out_name": (self.talk_out_combo.currentData() or ("", ""))[0],
            "talk_out_hostapi": (self.talk_out_combo.currentData() or ("", ""))[1],
            "talk_voice": self.talk_voice_combo.currentData() or "en-US-AndrewNeural",
        })
        save_config(self.cfg)

    # ------------------------------------------------- režim počúvania
    def _apply_mode(self, save: bool = True) -> None:
        mode = self.mode_combo.currentData() or "ptt"
        self.stack.setCurrentIndex(0 if mode == "ptt" else 1)
        self.cfg["mode"] = mode
        if mode != "ptt":
            self.stop_recording()
        else:
            self.stop_listening()
        if save:
            self._save_prefs()
            self.log("Režim: " + ("hovorím ja (SK→EN, PTT)"
                                  if mode == "ptt" else "počúvam hovor (EN→SK)"), "#8ab4f8")

    def _toggle_listening(self) -> None:
        if self.listener is not None:
            self.stop_listening()
        else:
            self.start_listening()

    def start_listening(self) -> None:
        data = self.listen_in_combo.currentData()
        dev = dev_mod.find(dev_mod.inputs(), *data) if data else None
        if dev is None:
            self.log("Nie je vybraný vstup zvuku hovoru.", "#f4776b")
            return
        out_data = self.listen_out_combo.currentData()
        out_dev = dev_mod.find(dev_mod.outputs(), *out_data) if out_data else None
        self._listen_out_idx = out_dev.index if out_dev else None
        self._listen_lang = self.listen_lang_combo.currentData() or "en"
        self._listen_voice = self.listen_voice_combo.currentData() or "sk-SK-LukasNeural"
        self._listen_echo_risk = self._compute_echo_risk(dev, out_dev)
        self.listen_queue = queue.Queue(maxsize=6)

        try:
            preset = LISTEN_PRESETS.get(self.listen_preset_combo.currentData() or "fast",
                                        LISTEN_PRESETS["fast"])
            self.listener = Listener(dev.index, **preset)
        except Exception as exc:
            self.listener = None
            self.log(f"Vstup sa nedá otvoriť: {exc}", "#f4776b")
            return

        self.listen_thread = threading.Thread(target=self._listen_loop, daemon=True)
        self.listen_thread.start()
        self._listen_worker = threading.Thread(target=self._listen_worker_loop, daemon=True)
        self._listen_worker.start()

        self.listen_btn.setText("■  Zastaviť počúvanie")
        self.listen_btn.setStyleSheet(
            "QPushButton { background:#e5484d; color:#fff; font-size:16px; font-weight:bold;"
            " border:none; border-radius:12px; }")
        self.log(f"Počúvam: {dev.name} [{dev.hostapi}] · "
                 f"{self._listen_lang.upper()} → {voice_lang(self._listen_voice).upper()} · "
                 f"do {out_dev.name if out_dev else 'default'}", "#8ab4f8")
        self.sig_status.emit("● Počúvam hovor…", "#7dd3a0")

    def stop_listening(self) -> None:
        if self.listener is not None:
            self.listener.stop()
        if self.listen_thread is not None:
            self.listen_thread.join(timeout=2.0)
        self.listener = None
        self.listen_thread = None
        try:
            self.listen_queue.put_nowait(None)
        except Exception:
            pass
        self._listen_worker = None
        self.listen_btn.setText("▶  Začať počúvanie")
        self.listen_btn.setStyleSheet(
            "QPushButton { background:#2563eb; color:#fff; font-size:16px; font-weight:bold;"
            " border:none; border-radius:12px; }")
        self.listen_level.setText("Zastavené")
        self.listen_level.setStyleSheet("color:#8b94a7;")

    def _listen_loop(self) -> None:
        try:
            self.listener.run(self._enqueue, on_level=lambda p, s: self.sig_level.emit(p, s))
        except Exception as exc:
            self.sig_log.emit(f"Počúvanie zlyhalo: {exc}", "#f4776b")
        finally:
            self.sig_log.emit("Počúvanie zastavené.", "#8b94a7")

    def _enqueue(self, utt: Utterance) -> None:
        try:
            self.listen_queue.put_nowait(utt)
        except queue.Full:
            try:
                self.listen_queue.get_nowait()
                self.listen_queue.put_nowait(utt)
            except Exception:
                pass

    def _listen_worker_loop(self) -> None:
        while True:
            try:
                utt = self.listen_queue.get(timeout=0.2)
            except queue.Empty:
                if self.listener is None:
                    return
                continue
            if utt is None:
                return

            listener = self.listener
            # Počúvanie sa pozastaví LEN ak hrozí, že by appka nahrala vlastný
            # preklad (Stereo Mix alebo mikrofón + reproduktory). Pri vstupe
            # z virtuálneho kábla a výstupe do slúchadiel sa nepozastavuje nic.
            on_play = None
            if listener is not None and self._listen_echo_risk:
                on_play = lambda dur, l=listener: l.mute_for(dur + 0.25)  # noqa: E731
            try:
                res = self.pipeline.process(
                    utt.audio, utt.samplerate, self._listen_lang, self._listen_voice,
                    self._listen_out_idx, emit=lambda s, t: self.sig_event.emit(s, t),
                    on_play=on_play)
            except Exception as exc:
                res = Result()
                res.warnings.append(f"Chyba: {exc}")
            self.sig_listen_result.emit(res)

    @staticmethod
    def _compute_echo_risk(in_dev, out_dev) -> bool:
        """Hrozí spätná väzba (appka by nahrala vlastný preklad)?"""
        iname = (in_dev.name or "").lower() if in_dev else ""
        oname = (out_dev.name or "").lower() if out_dev else ""
        if "stereo mix" in iname or "loopback" in iname or "what u hear" in iname:
            return True
        if "cable" in iname or "virtual" in iname:
            return False
        speakerish = any(w in oname for w in ("speaker", "reproduktor"))
        headphonish = any(w in oname for w in ("headphone", "headset", "slúchad"))
        return speakerish and not headphonish

    def _on_level(self, peak: float, state: str) -> None:
        bars = min(10, int(peak * 60))
        meter = "█" * bars + "·" * (10 - bars)
        label = {"idle": "ticho", "speech": "reč", "paused": "prehrávam preklad"}.get(state, state)
        color = "#7dd3a0" if state == "speech" else ("#f5b455" if state == "paused" else "#8b94a7")
        self.listen_level.setText(f"{label}  {meter}  peak {peak:.3f}")
        self.listen_level.setStyleSheet(f"color:{color};")

    def _on_listen_result(self, res: Result) -> None:
        if res.warnings and not res.translation:
            self.sig_status.emit(res.warnings[-1][:100], "#f5b455")
            return
        if res.translation:
            self.sig_status.emit(
                f"✔ {res.text[:40]}… → {res.t_mt:.2f}s · TTS {res.t_tts:.2f}s", "#7dd3a0")

    def _listen_preset_changed(self) -> None:
        """Zmena dĺžky viet za behu - Listener číta parametre v každom cykle."""
        preset = self.listen_preset_combo.currentData() or "fast"
        params = LISTEN_PRESETS.get(preset, LISTEN_PRESETS["fast"])
        if self.listener is not None:
            self.listener.apply_params(**params)
            self.log(f"Dĺžka viet: {self.listen_preset_combo.currentText()} "
                     f"(ticho {params['silence_end']:.2f} s, max {params['max_len']:.0f} s)",
                     "#8ab4f8")
        self._save_prefs()

    # ------------------------------- hovorenie do hovoru počas počúvania
    def start_talk(self) -> None:
        """Držanie tlačidla: nahrávaj seba, počúvanie beží ďalej."""
        if self._talking:
            return
        data = self.talk_mic_combo.currentData()
        mic = dev_mod.find(dev_mod.inputs(), *data) if data else None
        if mic is None:
            self.log("Nie je vybraný mikrofón pre hovorenie.", "#f4776b")
            return
        try:
            self.recorder.open(mic.index)
        except RuntimeError as exc:
            self.log(str(exc), "#f4776b")
            return
        self.recorder.start_capture()
        self._talking = True
        self._talk_started = time.perf_counter()
        self.talk_btn.setText("● NAHRÁVAM…  (pusti)")
        self.talk_status.setText("● Nahrávam — počúvanie beží ďalej.")
        self.talk_status.setStyleSheet("color:#f4776b;")

    def stop_talk(self) -> None:
        if not self._talking:
            return
        self._talking = False
        audio, sr = self.recorder.stop_capture()
        dur = len(audio) / sr if sr else 0.0
        self.talk_btn.setText("🎤  DRŽ A HOVOR  (pošle sa do hovoru)")
        if dur < 0.3:
            self.talk_status.setText("Príliš krátke – nič sa neposlalo.")
            self.talk_status.setStyleSheet("color:#f5b455;")
            return
        self.talk_status.setText(f"⏳ Prekladám {dur:.1f} s…")
        self.talk_status.setStyleSheet("color:#f5b455;")
        threading.Thread(target=self._talk_work, args=(audio, sr), daemon=True).start()

    def _talk_work(self, audio: np.ndarray, sr: int) -> None:
        data = self.talk_out_combo.currentData()
        out_dev = dev_mod.find(dev_mod.outputs(), *data) if data else None
        voice = self.talk_voice_combo.currentData() or "en-US-AndrewNeural"
        in_data = (self.listen_in_combo.currentData() or ("", ""))[0] or ""
        same_cable = (out_dev is not None and "cable" in (out_dev.name or "").lower()
                      and "cable" in in_data.lower())
        # keď posielame do toho istého kábla, ktorý počúvame, na čas prehratia
        # sa počúvanie utlmí - inak by appka prekladala sama seba
        on_play = None
        if same_cable and self.listener is not None:
            on_play = lambda dur, l=self.listener: l.mute_for(dur + 0.4)  # noqa: E731
        try:
            res = self.pipeline.process(
                audio, sr, "sk", voice, out_dev.index if out_dev else None,
                emit=lambda s, t: self.sig_event.emit(s, t), on_play=on_play)
        except Exception as exc:
            res = Result()
            res.warnings.append(f"Chyba: {exc}")
        self.sig_talk_result.emit(res)

    def _on_talk_result(self, res: Result) -> None:
        if res.warnings and not res.translation:
            self.talk_status.setText(res.warnings[-1][:110])
            self.talk_status.setStyleSheet("color:#f5b455;")
            return
        if res.translation:
            self.talk_status.setText(f"✔ Poslané: {res.translation[:80]}")
            self.talk_status.setStyleSheet("color:#7dd3a0;")
        else:
            self.talk_status.setText("Nerozpoznané – skús znova.")
            self.talk_status.setStyleSheet("color:#f5b455;")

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
        if self.mode_combo.currentData() != "ptt":
            return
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
        if self.mode_combo.currentData() == "ptt" and etype in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
                if QApplication.activePopupWidget() is None:
                    if etype == QEvent.Type.KeyPress:
                        self.start_recording()
                    else:
                        self.stop_recording()
                    return True
        return super().eventFilter(obj, event)

    def start_recording(self) -> None:
        if self.mode_combo.currentData() != "ptt":
            return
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
            self.stop_listening()
        except Exception:
            pass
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
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception:  # pythonw nemá konzolu - bez tohto by chyba zmizla
        import traceback
        crash = Path(__file__).with_name("crash.log")
        try:
            crash.write_text(traceback.format_exc(), encoding="utf-8")
        except OSError:
            pass
        raise

"""Live Voice Translator - dva paralelné kanály, bez tlačidiel na štart.

Každý kanál je dvojica (vstup -> preklad -> výstup) a beží stále:
počúva vstup, delí reč na vety, prekladá a prehráva do výstupu.

Kanál 1 (typicky): mikrofón (SK)        -> CABLE Input   (protistrana počuje po anglicky)
Kanál 2 (typicky): loopback repro (EN)  -> slúchadlá     (ty počuješ po slovensky)

Jediné tlačidlo prepína oba kanály do režimu „neprekladaj, len presúvaj":
zvuk ide z vstupu na výstup bez rozpoznávania a bez syntézy.

Loopback (WASAPI) číta to, čo zariadenie prehráva - netreba druhý virtuálny kábel.
"""
from __future__ import annotations

import queue
import re
import sys
import threading
import time
from pathlib import Path

import numpy as np
import sounddevice as sd
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QApplication, QComboBox, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
    QMainWindow, QPushButton, QTextEdit, QVBoxLayout, QWidget,
)

sys.path.insert(0, str(Path(__file__).resolve().parent))

from core import devices as dev_mod
from core import naming                     # noqa: E402
from core import loopback as lb_mod
from core.context import DialogueContext
from core.echo import EchoGuard, RepeatGuard
from core.playback import PlaybackQueue                     # noqa: E402
from core.dsp import StreamingResampler, resample_fft                       # noqa: E402
from core.listen import Listener                        # noqa: E402
from core.pipeline import Result, VoicePipeline          # noqa: E402
from core.settings import (                             # noqa: E402
    LANGS, LISTEN_PRESETS, VOICES, load_config, load_env, save_config, voice_lang,
)
from core import tts as tts_mod                          # noqa: E402

APP_TITLE = "Live Voice Translator"
BLOCK_SEC = 0.05

DARK = """
QWidget { background: #14161a; color: #e6e8ee; font-size: 13px; }
QGroupBox { border: 1px solid #2a2f3a; border-radius: 8px; margin-top: 14px; padding: 10px; }
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; color: #8b94a7; font-weight: bold; }
QComboBox { background: #1d2129; border: 1px solid #323a47; border-radius: 6px; padding: 6px 8px; }
QComboBox QAbstractItemView { background: #1d2129; selection-background-color: #2b6cb0; }
QPushButton { background: #242a34; border: 1px solid #323a47; border-radius: 6px; padding: 6px 10px; }
QPushButton:hover { background: #2c3542; }
QTextEdit { background: #0f1115; border: 1px solid #2a2f3a; border-radius: 8px; }
"""


# ------------------------------------------------------------------ zoznamy
def input_items() -> list[tuple[str, tuple]]:
    items: list[tuple[str, tuple]] = []
    for d in dev_mod.inputs():
        items.append((f"{d.name}  [{d.hostapi}]", ("dev", d.index, d.name, d.hostapi)))
    for spk in lb_mod.speakers():
        items.append((f"{spk}  [Loopback]", ("loopback", spk)))
    return items


def output_items() -> list[tuple[str, tuple]]:
    return [(x.label(), (x.index, x.name, x.hostapi)) for x in dev_mod.outputs()]


# -------------------------------------------------------------------- kanál
def preset_of(cfg: dict | None) -> dict:
    """Režim počúvania podľa konfigurácie (fast/balanced/calm).

    Predtým bol „fast" napevno, takže `listen_preset` v konfigurácii bol mŕtvy
    údaj a režim sa nedal zmeniť.
    """
    name = str((cfg or {}).get("listen_preset") or "fast")
    return LISTEN_PRESETS.get(name, LISTEN_PRESETS["fast"])


class ChannelRunner:
    """Jeden kanál: buď prekladá, alebo len presúva zvuk (bypass).

    Vlákna dostávajú frontu a listener ako argumenty, nie cez `self`.
    Pri reštarte kanála (zmena comba, prepnutie bypass) by starý worker inak
    siahol na novú frontu a spracoval tie isté výpovede dvakrát - dva hlasy
    naraz a dvojitá spotreba API.
    """

    def __init__(self, name: str, pipeline: VoicePipeline, emit, log) -> None:
        self.name = name
        self.pipeline = pipeline
        self.emit = emit
        self.log = log
        self.spec: tuple | None = None
        self.preset: dict = LISTEN_PRESETS["fast"]
        self.src_lang = "sk"
        self.voice = "en-US-AriaNeural"
        self.out_index: int | None = None
        self.echo_risk = False
        self.bypass = False
        self.playback: PlaybackQueue | None = None
        self.echo: EchoGuard | None = None
        self.repeats: RepeatGuard | None = None
        self.context: DialogueContext | None = None

        self.listener: Listener | None = None
        self.thread: threading.Thread | None = None
        self.worker: threading.Thread | None = None
        self.queue: queue.Queue = queue.Queue(maxsize=8)
        self._stop = threading.Event()

    # --- nastavenie
    @staticmethod
    def _same_device(a: str, b: str) -> bool:
        """True = vstup a výstup sú to isté fyzické zariadenie.

        Samotné pravidlo žije v `core/naming.py` (bez PyQt6), aby sa dalo
        testovať `tools/same_device_test.py` bez GUI a bez zvukovky.

        Prečo na tom záleží: ak sú to isté zariadenie, mikrofón sa počas
        prehrávania stíši. Falošné False znamená, že kanál prehrá preklad do
        reproduktora, ktorý jeho vlastný mikrofón sníma — a prekladá sám seba.
        """
        return naming.same_device(a, b)

    def configure(self, spec: tuple, src_lang: str, voice: str,
                  out_index: int | None, preset: dict, bypass: bool) -> None:
        self.spec = spec
        self.src_lang = src_lang
        self.voice = voice
        self.out_index = out_index
        self.preset = preset
        self.bypass = bypass
        in_name = spec[1] if spec[0] == "loopback" else spec[2]
        out_name = ""
        for d in dev_mod.outputs():
            if d.index == out_index:
                out_name = d.name
                break
        self.echo_risk = bool(spec[0] == "loopback" and out_name
                              and self._same_device(in_name, out_name))

    # --- beh
    def start(self) -> None:
        self.stop()
        self._stop = threading.Event()
        q: queue.Queue = queue.Queue(maxsize=8)
        self.queue = q

        stop_ev = self._stop
        if self.bypass:
            self.thread = threading.Thread(target=self._passthrough_loop, args=(stop_ev,),
                                           daemon=True)
            self.thread.start()
            return

        try:
            listener = (Listener(source=lb_mod.LoopbackStream(self.spec[1]), **self.preset)
                        if self.spec[0] == "loopback"
                        else Listener(self.spec[1], **self.preset))
        except Exception as exc:
            self.listener = None
            self.log(f"{self.name}: vstup sa nedá otvoriť — {exc}", "#f4776b")
            return

        self.listener = listener
        # prehrávanie beží vo vlastnom vlákne: worker berie ďalšiu vetu hneď,
        # namiesto čakania na koniec zvuku (6,5 s vety = 7,4 s blokovania)
        self.playback = PlaybackQueue(
            on_start=lambda dur: (listener.mute_for(dur + 0.25) if self.echo_risk else None),
            log=self.log)
        self.playback.start()
        self.thread = threading.Thread(target=self._listen_loop, args=(listener, q, stop_ev),
                                       daemon=True)
        # konfigurácia sa odovzdáva pri štarte: starý worker, ktorý ešte
        # dobieha (napr. v HTTP volaní po join timeout), inak prehrá do NOVÉHO
        # zariadenia novým hlasom
        # playback patrí do snapshotu: starý worker, ktorý sa spamätá po
        # join-timeoute, nesmie prehrať starú vetu do NOVEJ fronty/zariadenia
        cfg = (self.src_lang, self.voice, self.out_index, self.echo_risk, self.playback)
        self.worker = threading.Thread(target=self._work_loop, args=(listener, q, stop_ev, cfg),
                                       daemon=True)
        self.thread.start()
        self.worker.start()

    def stop(self) -> None:
        self._stop.set()
        if self.playback is not None:
            self.playback.stop()
            self.playback = None
        listener = self.listener
        q = self.queue
        if listener is not None:
            listener.stop()
        try:
            q.put_nowait(None)          # prebudí worker
        except Exception:
            pass
        for thread in (self.thread, self.worker):
            if thread is not None and thread.is_alive():
                thread.join(timeout=4.0)
        self.listener = None
        self.thread = None
        self.worker = None

    @property
    def running(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    # --- preklad
    def _listen_loop(self, listener: Listener, q: queue.Queue, stop_ev: threading.Event) -> None:
        try:
            listener.run(lambda u: self._enqueue(q, u),
                         on_level=lambda p, s: self.emit(("level", self.name, p, s)))
        except Exception as exc:
            self.log(f"{self.name}: počúvanie zlyhalo — {exc}", "#f4776b")
            self.emit(("dead", self.name, str(exc)))

    @staticmethod
    def _enqueue(q: queue.Queue, utterance) -> None:
        try:
            q.put_nowait(utterance)
        except queue.Full:
            try:
                q.get_nowait()
                q.put_nowait(utterance)
            except Exception:
                pass

    def _work_loop(self, listener: Listener, q: queue.Queue,
                   stop_ev: threading.Event, cfg: tuple) -> None:
        src_lang, voice, out_index, echo_risk, playback = cfg
        # stop_ev je vlastný tomuto spusteniu: self._stop sa pri reštarte
        # prepíše novým (nenastaveným) eventom a staré vlákno by bežalo ďalej
        while not stop_ev.is_set():
            try:
                utterance = q.get(timeout=0.2)
            except queue.Empty:
                if listener.stop_event.is_set():
                    return
                continue
            if utterance is None:
                return
            on_play = None
            if echo_risk:
                on_play = lambda dur, l=listener: l.mute_for(dur + 0.25)  # noqa: E731
            try:
                res = self.pipeline.process(
                    utterance.audio, utterance.samplerate, src_lang, voice,
                    out_index,
                    emit=lambda stage, text: self.emit(("stage", self.name, stage, text)),
                    on_play=on_play, playback=playback,
                    echo=self.echo, channel=self.name, repeats=self.repeats,
                    context=self.context)
            except Exception as exc:
                res = Result()
                res.warnings.append(f"Chyba: {exc}")
            self.emit(("result", self.name, res))
            if stop_ev.is_set():
                return

    # --- bypass: vstup -> výstup bez prekladu
    def _passthrough_loop(self, stop_ev: threading.Event) -> None:
        source = None
        in_stream = None
        resampler = None
        try:
            if self.spec[0] == "loopback":
                source = lb_mod.LoopbackStream(self.spec[1])
                source.start()
                in_sr = int(source.samplerate)
                read = source.read
            else:
                info = sd.query_devices(self.spec[1])
                in_sr = int(info["default_samplerate"])
                in_stream = sd.InputStream(device=self.spec[1], channels=1, samplerate=in_sr,
                                           dtype="float32", blocksize=int(in_sr * BLOCK_SEC))
                in_stream.start()
                read = lambda n: in_stream.read(n)[0].reshape(-1).astype(np.float32)  # noqa: E731

            if self.out_index is None:
                self.log(f"{self.name}: bypass bez výstupu", "#f4776b")
                return

            # ak výstup zvládne vstupnú frekvenciu, neprevzorkováva sa vôbec
            out_sr = in_sr
            try:
                sd.check_output_settings(device=self.out_index, samplerate=in_sr,
                                         channels=1, dtype="float32")
            except Exception:
                out_sr = int(sd.query_devices(self.out_index)["default_samplerate"])
                resampler = StreamingResampler(in_sr, out_sr)

            n = max(1, int(in_sr * BLOCK_SEC))
            # blocksize je v počte vzoriek VÝSTUPU; pri prevzorkovaní je to
            # iná hodnota než vstupný blok
            out_n = max(1, int(out_sr * BLOCK_SEC))
            with sd.OutputStream(device=self.out_index, samplerate=out_sr, channels=1,
                                 dtype="float32", blocksize=out_n) as out:
                self.log(f"{self.name}: LEN PRESÚVAM {in_sr} → {out_sr} Hz", "#8ab4f8")
                while not stop_ev.is_set():
                    block = read(n)
                    if block.size == 0:
                        time.sleep(0.01)
                        continue
                    if resampler is not None:
                        block = resampler.process(block)
                        if block.size == 0:
                            continue
                    try:
                        out.write(np.ascontiguousarray(block.reshape(-1, 1), dtype=np.float32))
                    except Exception as exc:
                        # odpojené slúchadlá počas behu: kanál zomrel, GUI to musí
                        # vedieť - inak svieti zelené "beží" a zvuk nikde
                        self.log(f"{self.name}: výstup zlyhal — {exc}", "#f4776b")
                        self.emit(("dead", self.name, str(exc)))
                        break
        except Exception as exc:
            self.log(f"{self.name}: presun zlyhal — {exc}", "#f4776b")
            self.emit(("dead", self.name, str(exc)))
        finally:
            try:
                if in_stream is not None:
                    in_stream.stop()
                    in_stream.close()
            except Exception:
                pass
            try:
                if source is not None:
                    source.close()
            except Exception:
                pass


# ---------------------------------------------------------------------- okno
class MainWindow(QMainWindow):
    sig_log = pyqtSignal(str, str)
    sig_event = pyqtSignal(object)
    sig_level = pyqtSignal(str, float, str)

    CHANNELS = (
        ("Kanál 1 — ja hovorím", "ch1", "sk", "en-US-AriaNeural"),
        ("Kanál 2 — počúvam hovor", "ch2", "en", "sk-SK-LukasNeural"),
    )

    def __init__(self) -> None:
        super().__init__()
        load_env()
        self.cfg = load_config()
        self.echo_guard = EchoGuard()
        self.repeat_guard = RepeatGuard()
        self.dialogue = DialogueContext()
        self.pipeline = VoicePipeline()
        self.runners: dict[str, ChannelRunner] = {}
        self.ui: dict[str, dict] = {}
        self.bypass = bool(self.cfg.get("bypass", False))

        self.setWindowTitle(APP_TITLE)
        self.setStyleSheet(DARK)
        self.resize(1100, 720)
        self._build_ui()
        self.sig_log.connect(self.log)
        self.sig_event.connect(self._on_event)
        self.sig_level.connect(self._on_level)
        self._refresh_devices()      # vnútri už robí _restore + _apply_all
        self.log("Oba kanály bežia. Tlačidlo prepína 'prekladá' / 'len presúva'.", "#7dd3a0")

    # ---------------------------------------------------------------- UI
    def _build_ui(self) -> None:
        root = QWidget()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(16, 12, 16, 12)
        outer.setSpacing(10)

        head = QHBoxLayout()
        title = QLabel(f"<b>{APP_TITLE}</b> · dva kanály, oba bežia stále")
        title.setStyleSheet("font-size: 16px;")
        head.addWidget(title)
        head.addStretch(1)
        self.refresh_btn = QPushButton("Obnoviť zariadenia")
        self.refresh_btn.clicked.connect(self._refresh_devices)
        head.addWidget(self.refresh_btn)
        outer.addLayout(head)

        body = QHBoxLayout()
        body.setSpacing(14)
        outer.addLayout(body, 1)

        left = QVBoxLayout()
        left.setSpacing(10)
        left_w = QWidget()
        left_w.setLayout(left)
        left_w.setFixedWidth(600)
        body.addWidget(left_w, 0)

        for title_text, key, src_lang, voice in self.CHANNELS:
            box = QGroupBox(title_text)
            # vypínač kanála: odškrtnutý kanál sa vôbec nespustí. Bez neho sa
            # nedá urobiť čistý dabing - kanál 1 by písal do kábla, ktorý
            # kanál 2 číta, a oba by sa prekladali navzájom.
            box.setCheckable(True)
            box.setChecked(True)
            grid = QGridLayout(box)
            grid.setContentsMargins(10, 14, 12, 10)
            grid.setVerticalSpacing(7)

            grid.addWidget(QLabel("Vstup:"), 0, 0)
            in_combo = QComboBox()
            in_combo.setMinimumWidth(350)
            grid.addWidget(in_combo, 0, 1)

            grid.addWidget(QLabel("Jazyk vstupu:"), 1, 0)
            lang_combo = QComboBox()
            for code in ("sk", "en", "de", "cs"):
                lang_combo.addItem(f"{LANGS[code]} ({code})", code)
            grid.addWidget(lang_combo, 1, 1)

            grid.addWidget(QLabel("Výstup:"), 2, 0)
            out_combo = QComboBox()
            grid.addWidget(out_combo, 2, 1)

            grid.addWidget(QLabel("Hlas (jazyk výstupu):"), 3, 0)
            voice_combo = QComboBox()
            for code in ("en", "sk", "de", "cs"):
                for voice_id, label in VOICES[code]:
                    voice_combo.addItem(f"{label}  ·  {voice_lang(voice_id)}", voice_id)
            grid.addWidget(voice_combo, 3, 1)

            state = QLabel("…")
            state.setStyleSheet("color:#8b94a7;")
            grid.addWidget(state, 4, 0)
            last = QLabel("—")
            last.setWordWrap(True)
            last.setStyleSheet("color:#8b94a7;")
            grid.addWidget(last, 4, 1)

            left.addWidget(box)
            self.ui[key] = {"in": in_combo, "lang": lang_combo, "out": out_combo,
                            "voice": voice_combo, "state": state, "last": last,
                            "box": box}

            runner = ChannelRunner(title_text.split(" — ")[0], self.pipeline,
                                   emit=lambda payload: self.sig_event.emit(payload),
                                   log=lambda text, color: self.sig_log.emit(text, color))
            self.runners[key] = runner
            # jeden guard pre oba kanály: kanál 2 prehrá, kanál 1 to nesmie prekladať
            runner.echo = self.echo_guard
            runner.repeats = self.repeat_guard
            runner.context = self.dialogue

            # zariadenie sa ukladá len pri zmene comba zariadenia; zmena jazyka
            # alebo hlasu nesmie prepísať uložený (napr. práve odpojený) mikrofón
            for kind, widget in (("dev", in_combo), ("cfg", lang_combo),
                                 ("dev", out_combo), ("cfg", voice_combo)):
                widget.currentIndexChanged.connect(
                    lambda _=0, k=key, kd=kind: self._apply_channel(k, user_dev=(kd == "dev")))
            box.toggled.connect(lambda on, k=key: self._set_channel_on(k, on))

        self.mode_btn = QPushButton()
        self.mode_btn.setMinimumHeight(48)
        self.mode_btn.clicked.connect(self._toggle_bypass)
        left.addWidget(self.mode_btn)
        left.addStretch(1)
        self._update_mode_button()

        right = QVBoxLayout()
        right.setSpacing(6)
        head2 = QHBoxLayout()
        head2.addWidget(QLabel("<b>Priebeh</b>"))
        clear_btn = QPushButton("Vymazať")
        clear_btn.setFixedWidth(90)
        head2.addWidget(clear_btn, alignment=Qt.AlignmentFlag.AlignRight)
        right.addLayout(head2)
        self.log_box = QTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setFont(QFont("Consolas", 10))
        right.addWidget(self.log_box, 1)
        clear_btn.clicked.connect(self.log_box.clear)
        body.addLayout(right, 1)

    def _update_mode_button(self) -> None:
        if self.bypass:
            self.mode_btn.setText("LEN PRESÚVAM — neprekladá sa   (klikni pre preklad)")
            self.mode_btn.setStyleSheet(
                "QPushButton { background:#f5b455; color:#2a1c00; font-size:14px; font-weight:bold;"
                " border:none; border-radius:10px; padding:10px; }")
        else:
            self.mode_btn.setText("PREKLADÁM   (klikni pre režim len presúvať)")
            self.mode_btn.setStyleSheet(
                "QPushButton { background:#10b981; color:#06231a; font-size:14px; font-weight:bold;"
                " border:none; border-radius:10px; padding:10px; }")

    # ------------------------------------------------------------ zariadenia
    def _refresh_devices(self) -> None:
        ins = input_items()
        outs = output_items()
        for widgets in self.ui.values():
            for combo, items in ((widgets["in"], ins), (widgets["out"], outs)):
                combo.blockSignals(True)
                combo.clear()
                for label, data in items:
                    combo.addItem(label, data)
                combo.blockSignals(False)
        self.log(f"Zariadenia: {len(ins)} vstupov (vrátane loopback), {len(outs)} výstupov.",
                 "#8ab4f8")
        self._restore()
        self._apply_all(save=False)

    def _restore(self) -> None:
        """Obnoví uložené voľby; pri prvom štarte odvodí rozumné defaulty."""
        defaults = {
            "ch1": {"in": ("headset", "microphone"), "out": ("cable input", "cable")},
            "ch2": {"in": ("loopback", "speakers"), "out": ("headphone", "headset")},
        }
        for _, key, src_lang, voice in self.CHANNELS:
            w = self.ui[key]
            w["box"].blockSignals(True)
            w["box"].setChecked(bool(self.cfg.get(f"{key}_on", True)))
            w["box"].blockSignals(False)
            for combo in (w["in"], w["lang"], w["out"], w["voice"]):
                combo.blockSignals(True)
            saved_in = self.cfg.get(f"{key}_in")
            if saved_in:
                if not self._select_in(w["in"], saved_in):
                    self._pick_fallback(w["in"], defaults[key]["in"], "input")
                    chosen = w["in"].currentText()
                    self.log(f"{key}: uložený vstup {saved_in} nie je pripojený — "
                             f"používam „{chosen}“ (uložená voľba zostáva)",
                             "#f5b455")
            else:
                self._pick_fallback(w["in"], defaults[key]["in"], "input")
            idx = w["lang"].findData(self.cfg.get(f"{key}_lang", src_lang))
            if idx >= 0:
                w["lang"].setCurrentIndex(idx)
            saved_out = self.cfg.get(f"{key}_out")
            if saved_out:
                if not self._select_out(w["out"], saved_out):
                    self._pick_fallback(w["out"], defaults[key]["out"], "output")
                    chosen = w["out"].currentText()
                    self.log(f"{key}: uložený výstup {saved_out} nie je pripojený — "
                             f"používam „{chosen}“ (uložená voľba zostáva)",
                             "#f5b455")
            else:
                self._pick_fallback(w["out"], defaults[key]["out"], "output")
            idx = w["voice"].findData(self.cfg.get(f"{key}_voice", voice))
            if idx >= 0:
                w["voice"].setCurrentIndex(idx)
            for combo in (w["in"], w["lang"], w["out"], w["voice"]):
                combo.blockSignals(False)

    #: slová, podľa ktorých je zariadenie virtuálny kábel (VB-CABLE, VoiceMeeter)
    VIRTUAL_MARKERS = ("cable", "vb-audio", "virtual", "voicemeeter")

    @classmethod
    def _pick_fallback(cls, combo: QComboBox, needles: tuple[str, ...], kind: str) -> None:
        """Náhrada za chýbajúce zariadenie.

        Poradie: kľúčové slová (to je zámer kanála — kanál 1 ide do CABLE Input,
        kanál 2 do slúchadiel) → systémový default → prvý použiteľný.

        Virtuálny kábel je zámer, nie náhrada: keď slúchadlá zmiznú, prehrávať
        preklad do „CABLE In" znamená, že ho nikto nepočuje (a pri loopbacku
        vzniká slučka). Preto sa kábel berie až vtedy, keď nič iné nie je.
        """
        def is_virtual(i: int) -> bool:
            text = combo.itemText(i).lower()
            return any(marker in text for marker in cls.VIRTUAL_MARKERS)

        for needle in needles:
            for i in range(combo.count()):
                if needle in combo.itemText(i).lower():
                    combo.setCurrentIndex(i)
                    return

        try:
            default_idx = sd.default.device[0 if kind == "input" else 1]
        except Exception:
            default_idx = -1
        for i in range(combo.count()):
            data = combo.itemData(i)
            if isinstance(data, tuple) and data and isinstance(data[0], int) \
                    and data[0] == default_idx and not is_virtual(i):
                combo.setCurrentIndex(i)
                return

        for i in range(combo.count()):
            if not is_virtual(i):
                combo.setCurrentIndex(i)
                return
        if combo.count():
            combo.setCurrentIndex(0)

    @staticmethod
    def _select_in(combo: QComboBox, wanted) -> bool:
        if not wanted:
            return False
        for i in range(combo.count()):
            data = combo.itemData(i)
            if data[0] == "loopback":
                if (isinstance(wanted, str) and wanted == data[1]) or \
                   (isinstance(wanted, (list, tuple)) and len(wanted) == 1 and wanted[0] == data[1]):
                    combo.setCurrentIndex(i)
                    return True
            else:
                if isinstance(wanted, (list, tuple)) and len(wanted) == 2:
                    if data[2] == wanted[0] and data[3] == wanted[1]:
                        combo.setCurrentIndex(i)
                        return True
        return False

    @staticmethod
    def _select_out(combo: QComboBox, wanted) -> bool:
        if not wanted or not isinstance(wanted, (list, tuple)) or len(wanted) != 2:
            return False
        for i in range(combo.count()):
            data = combo.itemData(i)
            if data[1] == wanted[0] and data[2] == wanted[1]:
                combo.setCurrentIndex(i)
                return True
        return False

    def _apply_all(self, save: bool) -> None:
        for _, key, _, _ in self.CHANNELS:
            self._apply_channel(key, save=False)
        if save:
            save_config(self.cfg)

    def _apply_channel(self, key: str, save: bool = True, user_dev: bool = False) -> None:
        w = self.ui[key]
        runner = self.runners[key]
        if not w["box"].isChecked():
            runner.stop()
            w["state"].setText("○ vypnutý")
            w["state"].setStyleSheet("color:#8b94a7; font-weight:bold;")
            self.cfg[f"{key}_on"] = False
            if save:
                save_config(self.cfg)
            return
        self.cfg[f"{key}_on"] = True
        spec = w["in"].currentData()
        out = w["out"].currentData()
        if not spec or not out:
            # zariadenie zmizlo (napr. odpojený Bluetooth): staré vlákna
            # nesmú zostať bežať na neplatnom zariadení
            runner.stop()
            w["state"].setText("○ bez zariadenia")
            w["state"].setStyleSheet("color:#f4776b; font-weight:bold;")
            return
        runner.configure(spec, w["lang"].currentData() or "sk",
                          w["voice"].currentData() or "en-US-AriaNeural",
                          out[0], preset_of(self.cfg), self.bypass)
        runner.start()
        w["state"].setText("● beží" if runner.running else "○ nebeží")
        w["state"].setStyleSheet("color:#7dd3a0; font-weight:bold;"
                                 if runner.running else "color:#f4776b; font-weight:bold;")
        # Zariadenie sa ukladá len pri zmene človekom. Inak by sa pri štarte
        # (keď Bluetooth headset ešte nie je pripojený) uložila náhrada a
        # pôvodná voľba by sa navždy stratila - presne to sa dialo.
        if user_dev:
            self.cfg[f"{key}_in"] = spec[1] if spec[0] == "loopback" else [spec[2], spec[3]]
            self.cfg[f"{key}_out"] = [out[1], out[2]]
        self.cfg[f"{key}_lang"] = w["lang"].currentData()
        self.cfg[f"{key}_voice"] = w["voice"].currentData()
        self.cfg["bypass"] = self.bypass
        if save:
            save_config(self.cfg)

    def _set_channel_on(self, key: str, on: bool) -> None:
        """Zapnutie/vypnutie kanála za behu - bez reštartu aplikácie."""
        self.cfg[f"{key}_on"] = bool(on)
        self._apply_channel(key, save=True)
        name = self.ui[key]["box"].title().split(" — ")[0]
        self.log(f"{name}: {'zapnutý' if on else 'vypnutý'}",
                 "#7dd3a0" if on else "#f5b455")

    def _toggle_bypass(self) -> None:
        self.bypass = not self.bypass
        self._update_mode_button()
        self._apply_all(save=True)
        self.log("Režim: " + ("LEN PRESÚVAM (bez prekladu)" if self.bypass else "PREKLADÁM"),
                 "#f5b455" if self.bypass else "#7dd3a0")

    # --------------------------------------------------------------- udalosti
    def _on_event(self, payload: tuple) -> None:
        kind = payload[0]
        if kind == "dead":
            _, name, msg = payload
            key = next((k for k, r in self.runners.items() if r.name == name), None)
            if key:
                self.ui[key]["state"].setText("○ spadol")
                self.ui[key]["state"].setStyleSheet("color:#f4776b; font-weight:bold;")
            self.log(f"{name}: kanál zastavený — {msg}", "#f4776b")
            return
        if kind == "stage":
            _, name, stage, text = payload
            color = {"stt": "#7dd3a0", "mt": "#8ab4f8", "warn": "#f5b455",
                     "error": "#f4776b", "done": "#6b7385"}.get(stage, "#8b94a7")
            if text.startswith("[") or stage in ("warn", "error"):
                self.log(f"{name}: {text}", color)
        elif kind == "result":
            _, name, res = payload
            key = next((k for k, r in self.runners.items() if r.name == name), None)
            if not key:
                return
            label = self.ui[key]["last"]
            text = res.translation or (res.warnings[-1] if res.warnings else "—")
            label.setText(text[:130])
            label.setStyleSheet("color:#7dd3a0;" if res.translation else "color:#f5b455;")
        elif kind == "level":
            _, name, peak, state = payload
            self.sig_level.emit(name, peak, state)

    def _on_level(self, name: str, peak: float, state: str) -> None:
        key = next((k for k, r in self.runners.items() if r.name == name), None)
        if not key:
            return
        bars = min(8, int(peak * 50))
        meter = "▮" * bars + "·" * (8 - bars)
        word = {"idle": "ticho", "speech": "reč", "paused": "čaká"}.get(state, state)
        label = self.ui[key]["state"]
        label.setText(f"● {word} {meter}")
        if state == "speech":
            label.setStyleSheet("color:#7dd3a0; font-weight:bold;")
        elif state == "paused":
            label.setStyleSheet("color:#f5b455; font-weight:bold;")
        else:
            # po skončení vety musí indikátor zhasnúť, inak na obrazovke
            # zostane visieť "● reč" po celé ticho
            label.setStyleSheet("color:#8b94a7; font-weight:bold;")

    def log(self, text: str, color: str = "#e6e8ee") -> None:
        # tie isté hlášky (napr. zahodené ticho) sa nezapisujú 50x za sebou;
        # opakovanie sa ohlási až keď prerazí prah. Zámerne bez `undo()`:
        # QTextEdit má v readonly režime funkčné Ctrl+Z a používateľ by si
        # prepísaním rozbil log.
        if getattr(self, "_last_log", None) == text:
            self._log_repeat = getattr(self, "_log_repeat", 1) + 1
            if self._log_repeat in (5, 20, 100, 500):
                stamp = time.strftime("%H:%M:%S")
                safe = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                self.log_box.append(f'<span style="color:#5d6474">{stamp}</span> '
                                    f'<span style="color:{color}">{safe} '
                                    f'<b>×{self._log_repeat}</b></span>')
            return
        self._last_log = text
        self._log_repeat = 1
        stamp = time.strftime("%H:%M:%S")
        safe = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        self.log_box.append(f'<span style="color:#5d6474">{stamp}</span> '
                            f'<span style="color:{color}">{safe}</span>')

    def closeEvent(self, event) -> None:
        for runner in self.runners.values():
            try:
                runner.stop()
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
    except Exception:
        import traceback
        crash = Path(__file__).with_name("crash.log")
        try:
            crash.write_text(traceback.format_exc(), encoding="utf-8")
        except OSError:
            pass
        raise

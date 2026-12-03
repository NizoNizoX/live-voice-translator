"""Priebežné počúvanie vstupu (protistrana z hovoru) s detekciou reči.

PTT sa na tento smer nehodí: druhý človek hovorí kedy chce. Preto sa vstup
člení na výpovede podľa energie - reč začína, keď úroveň vyskočí nad šumové
dno, a končí, keď je ticho dosť dlho (alebo keď výpoveď prekročí maximum).

Vstup môže byť:
- mikrofón / virtuálny kábel cez sounddevice (`device`)
- WASAPI loopback ľubovoľného reproduktora cez `core.loopback.LoopbackStream`
  (`source`) - netreba druhý kábel, stačí počúvať výstup, na ktorý hrá Teams.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable

import numpy as np
import sounddevice as sd


@dataclass
class Utterance:
    """Jedna súvislá rečová pasáž z počúvaného vstupu."""
    audio: np.ndarray
    samplerate: int
    peak: float
    rms: float = 0.0

    @property
    def duration(self) -> float:
        return len(self.audio) / float(self.samplerate) if self.samplerate else 0.0


class Listener:
    """Blokujúci cyklus: čítaj bloky, skladaj výpovede, volaj `on_utterance`."""

    def __init__(self, device: int | None = None, samplerate: int | None = None,
                 min_speech: float = 0.35, silence_end: float = 0.55,
                 max_len: float = 12.0, pre_roll: float = 0.30,
                 block: float = 0.05, floor_floor: float = 0.006,
                 rel: float = 3.0, source=None, floor_rms: float = 0.004,
                 rel_rms: float = 2.5):
        self.device = device
        self.source = source           # napr. LoopbackStream; inak mikrofón
        if samplerate:
            self.samplerate = int(samplerate)
        elif source is not None:
            self.samplerate = int(source.samplerate)
        else:
            self.samplerate = int(sd.query_devices(device)["default_samplerate"])
        self.min_speech = min_speech
        self.silence_end = silence_end
        self.max_len = max_len
        self.pre_roll = pre_roll
        self.block = block
        self.floor_floor = floor_floor
        self.rel = rel
        self.floor_rms = floor_rms
        self.rel_rms = rel_rms
        self.stop_event = threading.Event()
        self._mute_until = 0.0
        self.last_peak = 0.0
        self.state = "idle"          # idle | speech | paused
        # stav členenia (aby prežil aj výmenu zdroja)
        self._buffer: list[np.ndarray] = []
        self._speech_len = 0.0
        self._loud_len = 0.0        # koľko z výpovede bola naozaj energia
        self._silence = 0.0
        self._speaking = False
        self._noise = floor_floor
        # RMS má vlastný prah; s floor_floor (0,006) bol počiatočný RMS prah
        # o 50 % vyšší a prvé vety po štarte sa zahadzovali, kým sa dno adaptovalo
        self._noise_rms = floor_rms

    # --- ovládanie
    def stop(self) -> None:
        self.stop_event.set()

    def mute_for(self, seconds: float) -> None:
        """Počas prehrávania vlastného prekladu nepočúvaj (inak sa nahrá sám)."""
        self._mute_until = max(self._mute_until, time.monotonic() + float(seconds))

    def apply_params(self, **kwargs) -> None:
        """Zmena citlivosti za behu (parametre sa čítajú v každom cykle)."""
        for key, value in kwargs.items():
            if hasattr(self, key) and value is not None:
                setattr(self, key, value)

    # --- hlavný cyklus
    def run(self, on_utterance: Callable[[Utterance], None],
            on_level: Callable[[float, str], None] | None = None) -> None:
        n = max(1, int(self.samplerate * self.block))
        if self.source is not None:
            self.source.start()
            try:
                while not self.stop_event.is_set():
                    block = self.source.read(n)
                    if block.size:
                        self._feed(block, on_utterance, on_level)
            finally:
                self.source.close()
            return

        with sd.InputStream(device=self.device, channels=1, samplerate=self.samplerate,
                            dtype="float32", blocksize=n) as stream:
            while not self.stop_event.is_set():
                block, _ = stream.read(n)
                self._feed(block.reshape(-1).astype(np.float32), on_utterance, on_level)

    def _split_point(self, audio: np.ndarray) -> int:
        """Index rezu v najtichšom mieste posledných ~1,5 s.

        Pri dosiahnutí max_len sa nesmie rezať naslepo: rez uprostred slova
        pokazí obe polovice. Hľadá sa preto najnižšia energia v okne 50 ms,
        čo je prakticky medzera medzi slovami.
        """
        sr = self.samplerate
        tail = min(len(audio), int(sr * 1.5))
        if tail < int(sr * 0.3):
            return len(audio)
        window = max(1, int(sr * 0.05))
        start = len(audio) - tail
        best_idx, best_val = start + tail // 2, None
        for idx in range(start, len(audio) - window, window):
            val = float(np.sqrt(np.mean(audio[idx:idx + window] ** 2)))
            if best_val is None or val < best_val:
                best_idx, best_val = idx + window // 2, val
        # aspoň 0,4 s musí zostať v ďalšej výpovedi
        return min(best_idx, len(audio) - int(sr * 0.4))

    def _feed(self, mono: np.ndarray, on_utterance, on_level) -> None:
        n_expected = max(1, int(self.samplerate * self.block))
        dur = len(mono) / float(self.samplerate)
        # zdroj môže vrátiť viac vzoriek naraz - spracuj po blokoch
        if len(mono) > n_expected * 1.5:
            step = n_expected
            # aj posledný neúplný kus sa musí spracovať, inak sa audio
            # v každom väčšom bloku o pár vzoriek skráti
            for start in range(0, len(mono), step):
                self._feed(mono[start:start + step], on_utterance, on_level)
            return

        peak = float(np.abs(mono).max()) if mono.size else 0.0
        rms = float(np.sqrt(np.mean(np.square(mono)))) if mono.size else 0.0
        self.last_peak = peak

        if time.monotonic() < self._mute_until:
            self._buffer.clear()
            self._speaking = False
            self._speech_len = 0.0
            self._silence = 0.0
            self.state = "paused"
            if on_level:
                on_level(peak, "paused")
            return

        # reč musí mať energiu (RMS), nie len jeden ostrý peak - inak prejde
        # klikanie a Whisper na šume halucinuje ("Thank you for your attention")
        thr_peak = max(self.floor_floor, self._noise * self.rel)
        thr_rms = max(self.floor_rms, self._noise_rms * self.rel_rms)
        loud = peak >= thr_peak and rms >= thr_rms
        keep = max(1, int(self.pre_roll / self.block))

        if not self._speaking:
            self._buffer.append(mono)
            if len(self._buffer) > keep:
                self._buffer = self._buffer[-keep:]
            if not loud:
                self._noise = 0.98 * self._noise + 0.02 * peak
                self._noise_rms = 0.98 * self._noise_rms + 0.02 * rms
            if loud:
                self._speaking = True
                self._speech_len = dur
                self._loud_len = dur
                self._silence = 0.0
                self.state = "speech"
        else:
            self._buffer.append(mono)
            self._speech_len += dur
            if loud:
                self._loud_len += dur
            self._silence = 0.0 if loud else self._silence + dur
            self.state = "speech"
            cut_by_length = self._speech_len >= self.max_len
            if self._silence >= self.silence_end or cut_by_length:
                audio = np.concatenate(self._buffer).reshape(-1)
                rest = np.zeros(0, dtype=np.float32)
                if cut_by_length and self._silence < self.silence_end:
                    # dlhá súvislá reč: rež v najtichšom mieste a zvyšok
                    # nechaj plynúť do ďalšej výpovede (inak sa slovo rozdelí)
                    idx = self._split_point(audio)
                    audio, rest = audio[:idx], audio[idx:]
                self._buffer = [rest] if rest.size else []
                self._speaking = bool(rest.size)
                utterance = Utterance(
                    audio=audio, samplerate=self.samplerate,
                    peak=float(np.abs(audio).max()) if audio.size else 0.0,
                    rms=float(np.sqrt(np.mean(np.square(audio)))) if audio.size else 0.0)
                self._speech_len = len(rest) / float(self.samplerate)
                self._silence = 0.0
                self.state = "speech" if rest.size else "idle"
                # min_speech sa meria na SKUTOČNEJ energii: jeden klik (0,05 s)
                # so štyrmi desatinami ticha za ním nesmie prejsť ako výpoveď
                if self._loud_len >= self.min_speech:
                    on_utterance(utterance)
                self._loud_len = self._speech_len
        if on_level:
            on_level(peak, self.state)

"""Priebežné počúvanie vstupu (protistrana z hovoru) s detekciou reči.

PTT sa na tento smer nehodí: druhý človek hovorí kedy chce. Preto sa vstup
člení na výpovede podľa energie - reč začína, keď úroveň vyskočí nad šumové
dno, a končí, keď je ticho dosť dlho (alebo keď výpoveď prekročí maximum).

Vstupom býva "Stereo Mix" (čo PC prehráva) alebo "CABLE Output" (ak výstup
hovoru ide do virtuálneho kábla).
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

    @property
    def duration(self) -> float:
        return len(self.audio) / float(self.samplerate) if self.samplerate else 0.0


class Listener:
    """Blokujúci cyklus: čítaj bloky, skladaj výpovede, volaj `on_utterance`."""

    def __init__(self, device: int, samplerate: int | None = None,
                 min_speech: float = 0.35, silence_end: float = 0.55,
                 max_len: float = 12.0, pre_roll: float = 0.30,
                 block: float = 0.05, floor_floor: float = 0.006,
                 rel: float = 3.0):
        self.device = device
        self.samplerate = samplerate or int(sd.query_devices(device)["default_samplerate"])
        self.min_speech = min_speech
        self.silence_end = silence_end
        self.max_len = max_len
        self.pre_roll = pre_roll
        self.block = block
        self.floor_floor = floor_floor
        self.rel = rel
        self.stop_event = threading.Event()
        self._mute_until = 0.0
        self.last_peak = 0.0
        self.state = "idle"          # idle | speech | paused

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
        keep = max(1, int(self.pre_roll / self.block))
        buffer: list[np.ndarray] = []
        speech_len = 0.0
        silence = 0.0
        speaking = False
        noise = self.floor_floor

        with sd.InputStream(device=self.device, channels=1, samplerate=self.samplerate,
                            dtype="float32", blocksize=n) as stream:
            while not self.stop_event.is_set():
                block, _ = stream.read(n)
                mono = block.reshape(-1).astype(np.float32)
                peak = float(np.abs(mono).max()) if mono.size else 0.0
                self.last_peak = peak

                if time.monotonic() < self._mute_until:
                    buffer.clear()
                    speaking = False
                    speech_len = 0.0
                    self.state = "paused"
                    if on_level:
                        on_level(peak, "paused")
                    continue

                threshold = max(self.floor_floor, noise * self.rel)
                loud = peak >= threshold

                if not speaking:
                    # priebežne si drž len pre_roll, aby výpoveď nezačínala v strede slova
                    buffer.append(mono)
                    if len(buffer) > keep:
                        buffer = buffer[-keep:]
                    if not loud:
                        noise = 0.98 * noise + 0.02 * peak
                    if loud:
                        speaking = True
                        speech_len = self.block
                        silence = 0.0
                        self.state = "speech"
                else:
                    buffer.append(mono)
                    speech_len += self.block
                    silence = 0.0 if loud else silence + self.block
                    self.state = "speech"
                    if silence >= self.silence_end or speech_len >= self.max_len:
                        audio = np.concatenate(buffer).reshape(-1)
                        buffer = []
                        speaking = False
                        to_send = Utterance(audio=audio, samplerate=self.samplerate,
                                            peak=float(np.abs(audio).max()) if audio.size else 0.0)
                        if to_send.duration >= self.min_speech:
                            on_utterance(to_send)
                        speech_len = 0.0
                        silence = 0.0
                        self.state = "idle"
                if on_level:
                    on_level(peak, self.state)

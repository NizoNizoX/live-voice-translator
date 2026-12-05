"""Prehrávanie mimo pracovného vlákna kanála.

Prehratie jednej vety blokuje 7,4 s (6,5 s zvuku + réžia). Kým znie, kanál
nespracúva ďalšiu výpoveď a fronta sa nalepuje. Tu sa prehratie odovzdá
vlastnému vláknu, ktoré drží poradie viet; worker medzitým prekladá ďalšiu.

Utlmenie počúvania (`on_start`) sa volá až tesne pred prvým zvukom, nie pri
zaradení do fronty - inak by kanál prestal počúvať priskoro.
"""
from __future__ import annotations

import queue
import threading
from collections.abc import Callable

import numpy as np

from . import tts as tts_mod

#: viac viet naraz znamená, že preklad je rýchlejší než reč - drž malý buffer
MAX_QUEUE = 6


class PlaybackQueue:
    """Poradové prehrávanie v samostatnom vlákne."""

    def __init__(self, on_start: Callable[[float], None] | None = None,
                 log: Callable[[str, str], None] | None = None) -> None:  # noqa: D401
        self._q: queue.Queue = queue.Queue(maxsize=MAX_QUEUE)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._on_start = on_start
        self._log = log
        self.played = 0
        self.dropped = 0
        self.errors = 0

    # --- ovládanie
    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._stop.set()
        try:
            self._q.put_nowait(None)
        except queue.Full:
            pass
        if self._thread is not None:
            self._thread.join(timeout=timeout)
            self._thread = None

    # --- fronta
    def submit(self, samples: np.ndarray, samplerate: int, device: int | None,
               gain: float = 1.0, duration: float = 0.0,
               on_play: Callable[[], None] | None = None,
               on_fail: Callable[[], None] | None = None) -> bool:
        """Zaradí vetu do fronty; `on_play` sa zavolá tesne pred prehratím.

        Callback patrí sem, nie do pipeline: fronta môže mať 40 s zdržanie a len
        tu je známe, kedy zvuk skutočne začne. Na tom závisí mute mikrofónu aj
        okno proti ozvene.
        """
        item = (samples, int(samplerate), device, float(gain), float(duration), on_play, on_fail)
        try:
            self._q.put_nowait(item)
            return True
        except queue.Full:
            # preklad je rýchlejší než reč: najstaršia veta sa zahodí, aby
            # prehrávanie nezostalo pozadu o desiatky sekúnd
            try:
                self._q.get_nowait()
                self._q.put_nowait(item)
                self.dropped += 1
                if self._log:
                    self._log("Prehrávanie nestíha — najstaršia veta zahodená", "#f5b455")
                return True
            except (queue.Empty, queue.Full):
                self.dropped += 1
                return False

    @property
    def pending(self) -> int:
        return self._q.qsize()

    # --- vlákno
    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                item = self._q.get(timeout=0.2)
            except queue.Empty:
                continue
            if item is None:
                return
            samples, samplerate, device, gain, duration, on_play, on_fail = item
            try:
                if on_play is not None:
                    on_play()
                elif self._on_start is not None:
                    # fallback pre volajúcich bez `on_play` (tools/*): pipeline
                    # posiela vlastný callback, takže sem sa nedostane
                    self._on_start(duration)
                tts_mod.play(samples, samplerate, device, gain=gain)
                self.played += 1
            except Exception as exc:                     # zariadenie odpojené, WASAPI chyba
                self.errors += 1
                # zvuk sa neozval - volajúci musí vziať späť registráciu ozveny
                if on_fail is not None:
                    try:
                        on_fail()
                    except Exception:
                        pass
                if self._log:
                    self._log(f"Prehratie zlyhalo: {exc}", "#f4776b")

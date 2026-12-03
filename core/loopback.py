"""WASAPI loopback: zachytenie zvuku z výstupného zariadenia bez kábla.

Windows umožňuje čítať to, čo zariadenie prehráva (loopback). Vďaka tomu
netreba druhý virtuálny kábel: appka jednoducho počúva ten istý výstup,
na ktorý hrá Teams.

Používa `soundcard` (Media Foundation). PortAudio/sounddevice loopback
nepodporuje, preto sú tu dve rôzne cesty k zvuku (mikrofón vs. loopback).
"""
from __future__ import annotations

import queue
import threading
import warnings

import numpy as np

try:
    import soundcard as sc
    try:
        from soundcard import SoundcardRuntimeWarning
        warnings.filterwarnings("ignore", category=SoundcardRuntimeWarning)
    except Exception:
        warnings.filterwarnings("ignore", message=".*data discontinuity.*")
except Exception:  # pragma: no cover
    sc = None

BLOCK = 1024


def speakers() -> list[str]:
    """Názvy reproduktorov, z ktorých sa dá čítať loopback."""
    if sc is None:
        return []
    try:
        return [s.name for s in sc.all_speakers()]
    except Exception:
        return []


def available() -> bool:
    return sc is not None and bool(speakers())


class LoopbackStream:
    """Čítanie zvuku, ktorý práve hrá zvolený reproduktor."""

    def __init__(self, speaker_name: str, block: int = BLOCK):
        if sc is None:
            raise RuntimeError("Chýba knižnica 'soundcard' (pip install soundcard).")
        self.speaker = speaker_name
        self.name = f"{speaker_name} [Loopback]"
        self.block = block
        self._mic = sc.get_microphone(id=str(speaker_name), include_loopback=True)
        self._rec = self._mic.recorder(samplerate=48000, channels=2)
        self.samplerate = int(self._rec.samplerate)
        self._q: queue.Queue = queue.Queue(maxsize=64)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._error: Exception | None = None

    def start(self) -> None:
        self._rec.__enter__()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                data = self._rec.record(numframes=self.block)
            except Exception as exc:
                # odpojené zariadenie: chybu si odlož, inak kanál
                # "beží" navždy a len ticho vracia prázdne vzorky
                self._error = exc
                break
            mono = np.asarray(data, dtype=np.float32).mean(axis=1)
            try:
                self._q.put_nowait(mono)
            except queue.Full:
                try:
                    self._q.get_nowait()
                    self._q.put_nowait(mono)
                except Exception:
                    pass

    def read(self, n: int) -> np.ndarray:
        if self._error is not None:
            raise RuntimeError(f"Loopback {self.speaker} zlyhal: {self._error}")
        out: list[np.ndarray] = []
        need = n
        while need > 0:
            try:
                block = self._q.get(timeout=0.2)
            except queue.Empty:
                break
            out.append(block)
            need -= len(block)
        if not out:
            return np.zeros(0, dtype=np.float32)
        return np.concatenate(out).astype(np.float32)

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=3.0)
        # __exit__ uvoľňuje WASAPI/COM objekt; ak record() ešte blokuje,
        # uvoľnenie za jeho chrbtom zhodí proces alebo vráti COM chybu
        if self._thread is not None and self._thread.is_alive():
            return
        try:
            self._rec.__exit__(None, None, None)
        except Exception:
            pass

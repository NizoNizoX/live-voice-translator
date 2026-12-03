"""Syntéza hlasu cez Edge TTS a prehratie na zvolené výstupné zariadenie.

Edge TTS vracia MP3 24 kHz; WASAPI v zdieľanom režime neprevzorkováva, preto
sa pred prehratím zisťujú podporované parametre zariadenia a vzorky sa
prevzorkujú na jeho natívnu frekvenciu. Inak `Invalid sample rate`.
"""
from __future__ import annotations

import asyncio
import io
import time

import edge_tts
import numpy as np
import sounddevice as sd
import soundfile as sf

from .dsp import resample_fft


class TTSError(RuntimeError):
    pass


async def _collect(text: str, voice: str, rate: str, volume: str) -> bytes:
    communicate = edge_tts.Communicate(text, voice, rate=rate, volume=volume)
    chunks: list[bytes] = []
    async for chunk in communicate.stream():
        if chunk.get("type") == "audio" and chunk.get("data"):
            chunks.append(chunk["data"])
    return b"".join(chunks)


def synthesize(text: str, voice: str, rate: str = "+0%", volume: str = "+0%") -> bytes:
    """Text -> MP3 bajty (bez dočasných súborov).

    Edge TTS občas zatvorí spojenie (1006 / NoAudioReceived). Jeden pokus
    navyše je lacnejší než stratená veta v hovore.
    """
    text = (text or "").strip()
    if not text:
        raise TTSError("Nie je čo syntetizovať (prázdny text).")
    last: Exception | None = None
    for attempt in range(3):
        try:
            audio = asyncio.run(_collect(text, voice, rate, volume))
            if audio:
                return audio
            last = TTSError("TTS nevrátilo žiadne audio.")
        except Exception as exc:  # sieť, 1006, NoAudioReceived
            last = exc
        time.sleep(0.35 * (attempt + 1))
    raise TTSError(f"TTS zlyhalo: {last}")


def decode(mp3: bytes) -> tuple[np.ndarray, int]:
    data, sr = sf.read(io.BytesIO(mp3), dtype="float32", always_2d=True)
    mono = data.mean(axis=1)
    return mono.astype(np.float32), int(sr)


def _fit_rate(samples: np.ndarray, samplerate: int, device: int | None) -> tuple[np.ndarray, int]:
    """Vráti vzorky a frekvenciu, ktorú zariadenie naozaj prijme."""
    try:
        sd.check_output_settings(device=device, samplerate=samplerate,
                                 channels=1, dtype="float32")
        return samples, samplerate
    except Exception:
        pass
    try:
        # pri device=None treba zistiť defaultný výstup, inak sa 24 kHz z Edge TTS
        # pošle do zariadenia, ktoré ich neprijme, a prehratie zlyhá
        info = sd.query_devices(None, "output") if device is None else sd.query_devices(device)
        native = int(info["default_samplerate"])
    except Exception:
        return samples, samplerate
    if native == samplerate or native <= 0:
        return samples, samplerate
    return resample_fft(samples, samplerate, native), native


def play(data: np.ndarray, samplerate: int, device: int | None, gain: float = 1.0) -> float:
    """Prehratie na konkrétne zariadenie; vráti trvanie v sekundách.

    Každé prehratie má vlastný OutputStream. `sd.play()` je globálny stav
    (jedno prehrávanie v procese) a pri dvoch kanáloch naraz padal.
    """
    samples = np.asarray(data, dtype=np.float32).reshape(-1)
    if gain != 1.0:
        samples = np.clip(samples * float(gain), -1.0, 1.0)
    samples, samplerate = _fit_rate(samples, samplerate, device)
    try:
        with sd.OutputStream(device=device, samplerate=samplerate, channels=1,
                             dtype="float32") as out:
            out.write(np.ascontiguousarray(samples.reshape(-1, 1), dtype=np.float32))
    except Exception as exc:
        raise TTSError(f"Prehratie na zariadenie {device} zlyhalo: {exc}") from exc
    return len(samples) / float(samplerate) if samplerate else 0.0


def speak(text: str, voice: str, device: int | None, gain: float = 1.0,
          rate: str = "+0%") -> tuple[np.ndarray, int]:
    """Syntéza + prehratie; vráti (vzorky, frekvenciu) pre prípadné ďalšie použitie."""
    mp3 = synthesize(text, voice, rate=rate)
    samples, sr = decode(mp3)
    play(samples, sr, device, gain=gain)
    return samples, sr


def beep(device: int | None, freq: float = 880.0, ms: int = 130, gain: float = 0.25) -> None:
    """Krátky tón - sluchová značka „nahrávam" / „koniec", aby človek nemusel
    pozerať na konzolu a vedel, kedy má prestať hovoriť."""
    sr = 48000
    n = max(1, sr * ms // 1000)
    tone = 0.5 * np.sin(2 * np.pi * freq * np.arange(n) / sr) * np.hanning(n)
    play(tone.astype(np.float32), sr, device, gain=gain)

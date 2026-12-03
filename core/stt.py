"""Prepis reči cez Groq Whisper (whisper-large-v3-turbo).

Z audia sa robí WAV v pamäti - žiadne dočasné súbory, ktoré by ostali ležať
na disku pri páde aplikácie.
"""
from __future__ import annotations

import io
import wave

import numpy as np
import requests

from .dsp import resample_fft
from .settings import api_key

GROQ_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
SUPPORTED_LANGS = {"sk", "en", "de", "cs"}
SAMPLE_RATE = 16000


class STTError(RuntimeError):
    pass


def to_wav_bytes(audio: np.ndarray, samplerate: int) -> bytes:
    """float32 mono -> 16 kHz 16-bit PCM WAV v pamäti (formát, ktorý Whisper čaká).

    Tichý zdroj (Stereo Mix, lacný mikrofón) sa pred odoslaním zosilní na
    rozumnú úroveň - Whisper inak na tichej nahrávke stráca konce slov.
    """
    mono = np.asarray(audio, dtype=np.float32).reshape(-1)
    mono = resample_fft(mono, samplerate, SAMPLE_RATE)
    top = float(np.max(np.abs(mono))) if mono.size else 0.0
    if 0.0005 < top < 0.10:
        mono = mono * min(20.0, 0.5 / top)
    pcm = np.clip(mono, -1.0, 1.0)
    pcm16 = (pcm * 32767.0).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm16.tobytes())
    return buf.getvalue()


class GroqSTT:
    def __init__(self, key: str | None = None, model: str = "whisper-large-v3-turbo", timeout: int = 60):
        self.key = (key if key is not None else api_key("GROQ_API_KEY")).strip()
        self.model = model
        self.timeout = timeout

    def transcribe(self, audio: np.ndarray, samplerate: int, language: str = "sk") -> str:
        if not self.key:
            raise STTError("Chýba GROQ_API_KEY (doplň ho do .env v koreni projektu).")
        wav = to_wav_bytes(audio, samplerate)
        if len(wav) <= 44:
            raise STTError("Nahrávka je prázdna.")

        data = {"model": self.model, "response_format": "text", "temperature": "0"}
        if language in SUPPORTED_LANGS:
            data["language"] = language

        try:
            res = requests.post(
                GROQ_URL,
                headers={"Authorization": f"Bearer {self.key}",
                         "User-Agent": "live-voice-translator/1.0"},
                files={"file": ("audio.wav", wav, "audio/wav")},
                data=data,
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise STTError(f"STT spojenie zlyhalo: {exc}") from exc

        if res.status_code != 200:
            raise STTError(f"STT HTTP {res.status_code}: {res.text[:200]}")
        return res.text.strip()

"""Prepis reči: Groq Whisper (online) alebo lokálny faster-whisper.

Groq free tier má limit 20 požiadaviek za minútu — pri dvoch kanáloch a
krátkych vetách sa prekročí veľmi ľahko. Preto:
- token bucket pustí max ~18 požiadaviek/min (spoločný pre oba kanály),
- na HTTP 429 sa čaká podľa hlavičky `retry-after` a skúša sa znova,
- v režime `auto` sa po vyčerpaní limitu prepne na lokálny model
  (faster-whisper na CPU, bez kvót, ale pomalší a menej presný).

Z audia sa robí WAV v pamäti - žiadne dočasné súbory.
"""
from __future__ import annotations

import io
import threading
import time
import wave

import numpy as np
import requests

#: jedno spojenie pre celý proces: nový TLS handshake na každú vetu je
#: 2-3 x za repliku a pri cieli ~2 s je to 100-300 ms, ktoré netreba platiť
SESSION = requests.Session()
_adapter = requests.adapters.HTTPAdapter(pool_connections=4, pool_maxsize=8)
SESSION.mount("https://", _adapter)

from .dsp import resample_fft
from .settings import api_key

GROQ_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
SUPPORTED_LANGS = {"sk", "en", "de", "cs"}
SAMPLE_RATE = 16000
#: koľko požiadaviek za minútu púšťame vlastným tempom (nie limit Groqu).
#: Free tier má 20/min, platený Developer 400/min - nastavuje sa z konfigurácie.
MAX_PER_MINUTE = 120


class STTError(RuntimeError):
    pass


class RateLimited(STTError):
    """Limit vyčerpaný - dá sa skúsiť iný backend."""


def _normalise(mono: np.ndarray) -> np.ndarray:
    top = float(np.max(np.abs(mono))) if mono.size else 0.0
    if 0.0005 < top < 0.10:
        mono = mono * min(20.0, 0.5 / top)
    return np.clip(mono, -1.0, 1.0)


def to_wav_bytes(audio: np.ndarray, samplerate: int) -> bytes:
    """float32 mono -> 16 kHz 16-bit PCM WAV v pamäti (formát, ktorý Whisper čaká)."""
    mono = _normalise(resample_fft(np.asarray(audio, dtype=np.float32).reshape(-1),
                                   samplerate, SAMPLE_RATE))
    pcm16 = (mono * 32767.0).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm16.tobytes())
    return buf.getvalue()


class TokenBucket:
    """Limit požiadaviek za minútu, spoločný pre všetky kanály v procese."""

    def __init__(self, per_minute: int = MAX_PER_MINUTE) -> None:
        self.per_minute = per_minute
        self._times: list[float] = []
        self._lock = threading.Lock()

    def set_limit(self, per_minute: int) -> None:
        """Free tier má 20 RPM, Developer 400 RPM - limit podľa plánu."""
        with self._lock:
            self.per_minute = max(1, int(per_minute))
            self._times = []

    def acquire(self, timeout: float = 25.0) -> bool:
        deadline = time.monotonic() + timeout
        while True:
            with self._lock:
                now = time.monotonic()
                self._times = [t for t in self._times if now - t < 60.0]
                if len(self._times) < self.per_minute:
                    self._times.append(now)
                    return True
                wait = 60.0 - (now - self._times[0])
            # ak by cakanie presiahlo deadline, je lepsie sa vzdat hned
            # (volajuci prepne na lokalny model); inak sa skratka dockaj
            if time.monotonic() + wait > deadline:
                return False
            time.sleep(max(0.05, min(1.0, wait)))


BUCKET = TokenBucket()


class GroqSTT:
    def __init__(self, key: str | None = None, model: str = "whisper-large-v3-turbo",
                 timeout: int = 60) -> None:
        self.key = (key if key is not None else api_key("GROQ_API_KEY")).strip()
        self.model = model
        self.timeout = timeout
        #: kým beží cooldown, Groq sa vôbec nevolá (viď 429 nižšie)
        self._cooldown_until = 0.0

    def transcribe(self, audio: np.ndarray, samplerate: int, language: str = "sk",
                   prompt_text: str = "") -> str:
        if not self.key:
            raise STTError("Chýba GROQ_API_KEY (doplň ho do .env v koreni projektu).")
        wav = to_wav_bytes(audio, samplerate)
        if len(wav) <= 44:
            raise STTError("Nahrávka je prázdna.")
        if time.monotonic() < self._cooldown_until:
            raise RateLimited(
                f"Groq je v cooldowne ešte {self._cooldown_until - time.monotonic():.0f} s "
                "(po 429) - skúšam lokálny model.")
        if not BUCKET.acquire():
            raise RateLimited(
                f"Vlastné tempo STT ({BUCKET.per_minute}/min) je vyčerpané - "
                "nie limit Groqu; zvýš stt_max_per_minute podľa svojho plánu.")

        # verbose_json nesie no_speech_prob a avg_logprob - podla nich sa daju
        # zahodit segmenty, ktore Whisper vymyslel na sume
        data = {"model": self.model, "response_format": "verbose_json", "temperature": "0"}
        if language in SUPPORTED_LANGS:
            data["language"] = language
        if prompt_text:
            # Whisper `prompt` nie je otázka, ale nápoveda slovníka: drží mená
            # (Kovostroj, Novák) a jednotky stabilné cez repliky
            data["prompt"] = prompt_text[-200:]

        for attempt in range(3):
            try:
                res = SESSION.post(
                    GROQ_URL,
                    headers={"Authorization": f"Bearer {self.key}",
                             "User-Agent": "live-voice-translator/1.0"},
                    files={"file": ("audio.wav", wav, "audio/wav")},
                    data=data,
                    timeout=self.timeout,
                )
            except requests.RequestException as exc:
                raise STTError(f"STT spojenie zlyhalo: {exc}") from exc

            if res.status_code == 200:
                return self._parse(res, audio_seconds=len(audio) / float(samplerate or 1))
            if res.status_code == 429:
                # po prvom 429 nemá zmysel skúšať to isté 3x: každý pokus je
                # ďalšia sekunda latencie. Radšej 45 s rovno lokálny model.
                header = res.headers.get("retry-after")
                try:
                    wait = float(str(header).rstrip("s")) if header else 0.0
                except ValueError:
                    wait = 0.0
                self._cooldown_until = time.monotonic() + max(30.0, min(wait, 60.0))
                raise RateLimited(
                    f"Groq 429: limit vyčerpaný, {self._cooldown_until - time.monotonic():.0f} s "
                    "sa nepýtam a idem na lokálny model.")
            raise STTError(f"STT HTTP {res.status_code}: {res.text[:200]}")
        raise RateLimited("Groq 429: limit vyčerpaný.")

    @staticmethod
    def _parse(response, audio_seconds: float = 0.0) -> str:
        """Poskladá text zo segmentov; zahodí tie, čo Whisper vymyslel.

        Kontroly sú rovnaké v duchu ako pri komerčných ASR (Google, Deepgram):
        segment musí mať nízku pravdepodobnosť „tu nie je reč", slušnú
        vierohodnosť a jeho trvanie musí sedieť s dĺžkou zvuku. Whisper na
        tichu vyrobí „Ďakujem za pozornosť." s trvaním 2 s z 0,6 s zvuku -
        to je nefyzikálne a zahodí sa celé.
        """
        try:
            payload = response.json()
        except ValueError:
            return response.text.strip()
        segments = payload.get("segments") or []
        if not segments:
            return (payload.get("text") or "").strip()
        keep: list[str] = []
        claimed = 0.0
        for seg in segments:
            text = (seg.get("text") or "").strip()
            if not text:
                continue
            if float(seg.get("no_speech_prob") or 0.0) > 0.55:
                continue
            if float(seg.get("avg_logprob") or 0.0) < -1.0:
                continue
            # slučka ("thank you thank you thank you") má vysoký kompresný pomer
            if float(seg.get("compression_ratio") or 0.0) > 2.4:
                continue
            try:
                claimed += max(0.0, float(seg.get("end", 0.0)) - float(seg.get("start", 0.0)))
            except (TypeError, ValueError):
                claimed += 0.0
            keep.append(text)

        if not keep:
            return ""
        # text nesmie trvať dlhšie než zvuk, z ktorého vznikol
        if audio_seconds > 0 and claimed > audio_seconds * 1.35 + 0.4:
            return ""
        return " ".join(keep).strip()


class LocalSTT:
    """faster-whisper na CPU - bez kvót, prvý beh načíta model (~5 s)."""

    _model = None
    _model_size: str | None = None
    _lock = threading.Lock()
    #: ctranslate2 nie je bezpečné volať z dvoch vlákien naraz
    _transcribe_lock = threading.Lock()

    def __init__(self, size: str = "small", threads: int = 4) -> None:
        self.size = size
        self.threads = threads

    def _load(self):
        from faster_whisper import WhisperModel
        with LocalSTT._lock:
            # veľkosť sa môže zmeniť v konfigurácii; načítaný model sa musí vymeniť
            if LocalSTT._model is None or LocalSTT._model_size != self.size:
                LocalSTT._model = WhisperModel(self.size, device="cpu",
                                               compute_type="int8", cpu_threads=self.threads)
                LocalSTT._model_size = self.size
            return LocalSTT._model

    def transcribe(self, audio: np.ndarray, samplerate: int, language: str = "sk") -> str:
        model = self._load()
        samples = _normalise(resample_fft(np.asarray(audio, dtype=np.float32).reshape(-1),
                                          samplerate, SAMPLE_RATE))
        if samples.size < SAMPLE_RATE * 0.2:
            return ""
        # POZOR: transcribe() vracia lenivý generátor - skutočná práca
        # (ctranslate2) prebieha až pri iterácii, preto musí byť iterácia
        # vnútri zámku, inak dve vlákna volajú model naraz
        with LocalSTT._transcribe_lock:
            segments, _ = model.transcribe(
                samples, language=language if language in SUPPORTED_LANGS else None,
                beam_size=1, vad_filter=True, condition_on_previous_text=False)
            return " ".join(seg.text.strip() for seg in segments).strip()


class STTEngine:
    """`auto`: Groq, pri 429 lokálny model. `groq` / `local` vynútené."""

    def __init__(self, provider: str = "auto", model_size: str = "small",
                 max_per_minute: int | None = None) -> None:
        self.provider = provider
        if max_per_minute:
            BUCKET.set_limit(max_per_minute)
        self.groq = GroqSTT()
        self.local = LocalSTT(model_size) if provider in ("auto", "local") else None
        self.last_backend = "groq"

    def transcribe(self, audio: np.ndarray, samplerate: int, language: str = "sk",
                   prompt_text: str = "") -> str:
        if self.provider == "local" and self.local is not None:
            self.last_backend = "local"
            return self.local.transcribe(audio, samplerate, language)
        try:
            text = self.groq.transcribe(audio, samplerate, language, prompt_text)
            self.last_backend = "groq"
            return text
        except RateLimited:
            if self.provider == "auto" and self.local is not None:
                self.last_backend = "local"
                return self.local.transcribe(audio, samplerate, language)
            raise

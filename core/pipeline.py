"""Reťazec PTT -> STT -> preklad -> TTS -> výstup.

Trieda je synchrónna a beží v pracovnom vlákne; o vlákna a signály sa stará
volajúci (GUI alebo CLI). Každý krok hlási priebeh cez `emit(stage, text)`.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

import threading
import time
from dataclasses import dataclass, field
from typing import Callable

import numpy as np

from . import dsp
from . import tts as tts_mod
from .verify import check as verify_translation

if TYPE_CHECKING:                       # len pre typovú kontrolu, nie import
    from .translate import DeepSeekTranslator, hint as verify_hint
from .filters import is_hallucination, is_tiny
from .settings import load_config, voice_lang
from .stt import STTEngine, STTError
from .translate import make_translator, TranslateError
from .tts import TTSError

Emit = Callable[[str, str], None]


@dataclass
class Result:
    text: str = ""
    translation: str = ""
    duration: float = 0.0
    t_stt: float = 0.0
    t_mt: float = 0.0
    t_tts: float = 0.0
    t_play: float = 0.0
    bypassed: bool = False
    warnings: list[str] = field(default_factory=list)

    @property
    def total(self) -> float:
        return self.t_stt + self.t_mt + self.t_tts


def _noop(stage: str, text: str) -> None:
    return None


class VoicePipeline:
    #: pod týmto trvaním nahrávky sa nič nespracúva (klik namiesto reči)
    MIN_SECONDS = 0.25
    #: pod týmto peakom je nahrávka ticho
    SILENCE_PEAK = 0.0015
    #: pod týmto RMS je to klik/šum, nie reč - do STT sa neposiela
    MIN_SPEECH_RMS = 0.007

    def __init__(self, stt: STTEngine | None = None, translator: DeepSeekTranslator | None = None,
                 min_seconds: float | None = None):
        cfg = load_config()
        self.stt = stt or STTEngine(provider=cfg.get("stt_provider", "auto"),
                                    max_per_minute=int(cfg.get("stt_max_per_minute", 18)))
        self.filter_hallucinations = bool(cfg.get("stt_filter_hallucinations", True))
        self._last_backend = "groq"
        self._backend_lock = threading.Lock()
        self.translator = translator or make_translator(cfg)
        if min_seconds is not None:
            self.MIN_SECONDS = float(min_seconds)

    def process(self, audio: np.ndarray, samplerate: int, src_lang: str, voice: str,
                out_device: int | None, bypass: bool = False, emit: Emit | None = None,
                gain: float = 1.0, play_audio: bool = True,
                on_play: Callable[[float], None] | None = None,
                playback=None, echo=None, channel: str = "",
                repeats=None, context=None) -> Result:
        emit = emit or _noop
        audio = np.asarray(audio, dtype=np.float32).reshape(-1)
        res = Result()
        res.duration = len(audio) / float(samplerate) if samplerate else 0.0

        if res.duration < self.MIN_SECONDS:
            res.warnings.append(f"Nahrávka je príliš krátka ({res.duration:.2f} s).")
            emit("warn", res.warnings[-1])
            return res

        peak = dsp.peak(audio)
        rms = float(np.sqrt(np.mean(np.square(audio)))) if audio.size else 0.0
        if peak < self.SILENCE_PEAK:
            res.warnings.append("Nahrávka je ticho (skontroluj mikrofón a úroveň vstupu).")
            emit("warn", res.warnings[-1])
            return res
        # Klik alebo šum má vysoký peak, ale nulovú súvislú energiu. Whisper na
        # tom vyrobí "Ďakujem za pozornosť." a my to zaplatíme (10 s minimum) -
        # preto sa také audio do STT vôbec neposiela.
        if rms < self.MIN_SPEECH_RMS:
            res.warnings.append(
                f"Zahodené (ticho: rms {rms:.4f} < {self.MIN_SPEECH_RMS:.3f}) - "
                "do STT sa neposiela, nič sa neplatí")
            emit("warn", res.warnings[-1])
            return res

        if bypass:
            emit("play", "Bypass: prehrávam pôvodný zvuk bez prekladu")
            t0 = time.perf_counter()
            # rovnaké pravidlo ako pri preklade: ak by výstup mohol vliezť do
            # vstupu (loopback), počas prehratia sa nepočúva
            if on_play:
                on_play(res.duration)
            try:
                res.t_play = tts_mod.play(audio, samplerate, out_device, gain=gain)
            except TTSError as exc:
                emit("error", str(exc))
                res.warnings.append(str(exc))
                return res
            res.bypassed = True
            emit("done", f"Bypass hotový ({time.perf_counter() - t0:.2f} s)")
            return res

        emit("stt", "Prepisujem reč (Groq Whisper)…")
        t0 = time.perf_counter()
        try:
            res.text = self.stt.transcribe(
                audio, samplerate, language=src_lang,
                prompt_text=context.last_text(src_lang) if context is not None else "")
        except STTError as exc:
            emit("error", str(exc))
            res.warnings.append(str(exc))
            return res
        res.t_stt = time.perf_counter() - t0
        backend = getattr(self.stt, "last_backend", "groq")
        with self._backend_lock:                 # pipeline je zdieľaný oboma kanálmi
            changed = backend != self._last_backend
            if changed:
                self._last_backend = backend
        if changed:
            emit("warn", "Groq limit vyčerpaný – prepis beží lokálne (pomalšie, menej presné)."
                 if backend == "local" else "Prepis späť na Groq.")
        if not res.text or len(res.text.strip()) < 2:
            res.warnings.append("Reč nebola rozpoznaná (žiadny text).")
            emit("warn", res.warnings[-1])
            return res
        # ozvena vlastného prehratia: kanál 2 hovorí do slúchadiel, ktorých
        # mikrofón počúva kanál 1 - bez tejto kontroly sa appka prekladá sama
        if echo is not None and echo.is_echo(channel, res.text):
            res.warnings.append(f"Zahodené (ozvena vlastného prekladu): „{res.text[:40]}\"")
            emit("warn", res.warnings[-1])
            res.text = ""
            return res

        if repeats is not None and repeats.is_repeat(channel, res.text):
            res.warnings.append(f"Zahodené (tá istá fráza dookola): „{res.text[:40]}\"")
            emit("warn", res.warnings[-1])
            res.text = ""
            return res

        if self.filter_hallucinations:
            peak = dsp.peak(audio)
            rms = float(np.sqrt(np.mean(np.square(audio)))) if audio.size else 0.0
            if is_hallucination(res.text, peak=peak, rms=rms):
                # pomenuj skutočný dôvod: úlomok vs. ticho (pri ladení to inak zavádza)
                reason = ("príliš krátke" if is_tiny(res.text)
                          else f"energia peak {peak:.3f}, rms {rms:.4f}")
                res.warnings.append(f"Zahodené ({reason}): „{res.text[:40]}\"")
                emit("warn", res.warnings[-1])
                res.text = ""
                return res
        # sem sa dostane len výpoveď, ktorá prešla ozvenou, opakovaním aj
        # energetickým filtrom - až teraz sa počíta do RepeatGuardu
        if repeats is not None:
            repeats.record(channel, res.text)
        emit("stt", f"[{src_lang.upper()}] {res.text}")

        tgt = voice_lang(voice)
        emit("mt", f"Prekladám {src_lang} → {tgt}…")
        t0 = time.perf_counter()
        # história replík: bez nej nemá model čo dosadiť do "pošli mi to"
        history = context.history() if context is not None else ""
        try:
            res.translation = self.translator.translate(res.text, src_lang, tgt,
                                                       history=history)
        except TranslateError as exc:
            emit("error", str(exc))
            res.warnings.append(str(exc))
            return res

        # správnosť: čísla, dni, negácia sa nesmú stratiť. Jeden opravný pokus
        # s explicitným pokynom je lacnejší než nesprávna veta v hovore.
        problems = verify_translation(res.text, res.translation, src_lang, tgt)
        if problems:
            emit("warn", f"Preklad stratil: {', '.join(problems)} — opravujem")
            try:
                better = self.translator.translate(res.text, src_lang, tgt,
                                                   history=history,
                                                   correction=verify_hint(problems))
                if better:
                    fixed = verify_translation(res.text, better, src_lang, tgt)
                    if len(fixed) < len(problems):
                        res.translation = better
                        problems = fixed
            except TranslateError as exc:
                res.warnings.append(f"Oprava prekladu zlyhala: {exc}")
            if problems:
                emit("warn", f"Preklad aj po oprave stratil: {', '.join(problems)}")
        res.t_mt = time.perf_counter() - t0
        # do pamäti ide originálny prepis (nie preklad) - aby sa chyby nekopili
        if context is not None:
            context.add(src_lang, res.text)
        if not res.translation:
            res.warnings.append("Preklad je prázdny.")
            emit("warn", res.warnings[-1])
            return res
        emit("mt", f"[{tgt.upper()}] {res.translation}")

        emit("tts", f"Syntetizujem hlas {voice}…")
        t0 = time.perf_counter()
        try:
            # najprv syntéza, potom prehratie: `on_play` dostane presnú dĺžku,
            # aby sa dalo pozastaviť počúvanie len na čas prehrávania.
            # Ozvena sa registruje až keď zvuk naozaj začne hrať - inak by sa
            # do pamäte dostala aj veta, ktorú TTS nezvládol alebo fronta zahodila.
            mp3 = tts_mod.synthesize(res.translation, voice)
            samples, sr = tts_mod.decode(mp3)
            duration = len(samples) / float(sr) if sr else 0.0
            def _starts_now() -> None:
                """Zvuk práve začína hrať: ozvena + stíšenie mikrofónu."""
                if echo is not None:
                    echo.register(channel, res.translation, duration)
                if on_play:
                    on_play(duration)

            def _play_failed() -> None:
                """Prehratie zlyhalo (zariadenie odpojené) - zvuk neodznel."""
                if echo is not None:
                    echo.unregister(channel, res.translation)

            if play_audio and playback is not None:
                # prehratie ide do vlastného vlákna: worker berie ďalšiu vetu
                # hneď, namiesto čakania 7 s na koniec zvuku. Callback ide do
                # fronty spolu s vetou, aby sa spustil až pri skutočnom prehratí
                # (fronta môže mať zdržanie desiatky sekúnd).
                playback.submit(samples, sr, out_device, gain, duration,
                                on_play=_starts_now, on_fail=_play_failed)
            elif play_audio:
                # priame prehratie (bez fronty): registruj až keď zvuk naozaj
                # ide von, a pri zlyhaní ho zase vezmi späť
                _starts_now()
                try:
                    tts_mod.play(samples, sr, out_device, gain=gain)
                except Exception:
                    _play_failed()
                    raise
            # `play_audio=False` (selftest, testy bez zvuku) sa neregistruje
            # vôbec: nič sa neprehralo, takže ozvena nemôže vzniknúť
        except TTSError as exc:
            emit("error", str(exc))
            res.warnings.append(str(exc))
            return res
        res.t_tts = time.perf_counter() - t0
        res.t_play = duration
        emit("done", f"Odovzdané na výstup {out_device} ({res.t_play:.1f} s zvuku)"
             if playback is not None else
             f"Prehrané na výstup {out_device} ({res.t_play:.1f} s zvuku)")
        return res

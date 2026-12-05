"""Prehrávanie v samostatnom vlákne: worker nesmie čakať na koniec zvuku.

A) PlaybackQueue: submit() sa vráti okamžite, vety sa prehrajú v poradí.
B) VoicePipeline: process() skončí skôr, než doznie prehratie.

    .venv\\Scripts\\python.exe -E -s tools/playback_test.py
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

import numpy as np                                    # noqa: E402

from core import pipeline as P                        # noqa: E402
from core import playback as PB                       # noqa: E402
from core import tts as TTS                           # noqa: E402

SR = 16000
TONE_S = 0.4


def tone(gain: float) -> np.ndarray:
    t = np.linspace(0, TONE_S, int(SR * TONE_S), endpoint=False)
    return (0.05 * gain * np.sin(2 * np.pi * 440 * t)).astype(np.float32)


def test_queue() -> bool:
    """Vety sa nesmú prehrávať súčasne a submit nesmie blokovať."""
    calls: list[float] = []
    real = PB.tts_mod.play

    def fake_play(data, samplerate, device, gain=1.0):
        start = time.perf_counter()
        time.sleep(TONE_S)                             # simulácia dĺžky zvuku
        calls.append(gain)
        return time.perf_counter() - start

    PB.tts_mod.play = fake_play
    try:
        q = PB.PlaybackQueue(log=lambda t, c: print("   log:", t))
        q.start()
        t0 = time.perf_counter()
        for i, g in enumerate((1.0, 2.0, 3.0)):
            q.submit(tone(g), SR, None, g, TONE_S)
        submit_time = time.perf_counter() - t0
        deadline = time.perf_counter() + 5
        while q.played < 3 and time.perf_counter() < deadline:
            time.sleep(0.02)
        total = time.perf_counter() - t0
        q.stop()
    finally:
        PB.tts_mod.play = real

    ok = (submit_time < 0.1 and q.played == 3 and calls == [1.0, 2.0, 3.0]
          and total >= 3 * TONE_S * 0.9)
    print(f"  submit 3 viet: {submit_time*1000:.0f} ms (limit 100 ms)")
    print(f"  prehrané: {q.played}, poradie: {calls}, spolu {total:.2f} s")
    return ok


def test_pipeline() -> bool:
    """process() sa musí vrátiť pred koncom prehratia."""
    played: list[float] = []

    class StubSTT:
        last_backend = "groq"

        def transcribe(self, audio, samplerate, language="sk", prompt_text=""):
            return "Toto je testovacia veta."

    class StubTranslator:
        def translate(self, text, src, tgt, history="", correction=""):
            return "This is a test sentence."

    real_syn, real_dec, real_play = TTS.synthesize, TTS.decode, TTS.play
    TTS.synthesize = lambda text, voice, rate="+0%", volume="+0%": b"x"
    TTS.decode = lambda mp3: (tone(1.0), SR)

    def slow_play(data, samplerate, device, gain=1.0):
        time.sleep(1.0)                                # 1 s zvuku
        played.append(time.perf_counter())
        return 1.0

    TTS.play = slow_play
    try:
        q = PB.PlaybackQueue()
        q.start()
        pipe = P.VoicePipeline(stt=StubSTT(), translator=StubTranslator())
        pipe.filter_hallucinations = False
        audio = (0.2 * np.sin(2 * np.pi * 300 * np.arange(SR) / SR)).astype(np.float32)
        t0 = time.perf_counter()
        res = pipe.process(audio, SR, "sk", "en-US-AriaNeural", None, playback=q)
        process_time = time.perf_counter() - t0
        time.sleep(1.3)                                # doznenie prehratia
        q.stop()
    finally:
        TTS.synthesize, TTS.decode, TTS.play = real_syn, real_dec, real_play

    ok = bool(res.translation) and process_time < 0.6 and len(played) == 1
    print(f"  process() sa vrátil za {process_time:.2f} s (limit 0,6 s), "
          f"prehratí: {len(played)}")
    return ok


def main() -> int:
    print("A) fronta prehrávania")
    a = test_queue()
    print(f"  {'ok' if a else 'CHYBA'}")
    print("B) pipeline s frontou")
    b = test_pipeline()
    print(f"  {'ok' if b else 'CHYBA'}")
    print("VYSLEDOK:", "OK" if a and b else "CHYBA")
    return 0 if a and b else 1


if __name__ == "__main__":
    sys.exit(main())

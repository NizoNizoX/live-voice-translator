"""Ticho nesmie stáť peniaze: bez reči sa STT nesmie zavolať.

Každé volanie Groqu sa fakturuje minimálne 10 s. Ak VAD prepustí klik alebo
šum, Whisper na ňom vyrobí „Ďakujem za pozornosť." a my to zaplatíme.

    .venv\\Scripts\\python.exe -E -s tools/silence_cost_test.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

import numpy as np                                  # noqa: E402

from core.pipeline import VoicePipeline              # noqa: E402

SR = 16000


class MustNotBeCalled:
    last_backend = "groq"

    def __init__(self) -> None:
        self.calls = 0

    def transcribe(self, *a, **kw):
        self.calls += 1
        raise AssertionError("STT sa zavolalo na ticho - platíme za halucináciu")


class StubTranslator:
    def translate(self, text, src, tgt, history="", correction=""):
        return text


def utterance(peak: float, rms: float, seconds: float = 1.0) -> np.ndarray:
    """Šum s presne zadaným peakom a RMS (napodobní klik alebo šum)."""
    n = int(SR * seconds)
    noise = np.random.normal(0, 1, n).astype(np.float32)
    noise /= np.sqrt(np.mean(noise ** 2))            # rms = 1
    noise *= rms
    noise[0] = peak                                  # jeden ostrý klik
    return noise.astype(np.float32)


def main() -> int:
    ok = True
    stt = MustNotBeCalled()
    pipe = VoicePipeline(stt=stt, translator=StubTranslator())
    cases = [
        ("klik + šum (z logu 23:03)", 0.021, 0.0035),
        ("silnejší klik (z logu 23:16)", 0.120, 0.0039),
        ("hraničné ticho", 0.060, 0.0055),
    ]
    for name, peak, rms in cases:
        res = pipe.process(utterance(peak, rms), SR, "sk", "en-US-AriaNeural", None)
        dropped = stt.calls == 0 and bool(res.warnings)
        ok = ok and dropped
        print(f"  {'ok ' if dropped else 'CHYBA'} {name}: STT volaní {stt.calls} | "
              f"{res.warnings[-1] if res.warnings else '—'}")

    # reč musí prejsť (kontrola, že gate neblokuje všetko)
    stt.calls = 0
    speech_like = (0.20 * np.sin(2 * np.pi * 220 * np.arange(SR) / SR)).astype(np.float32)
    try:
        pipe.process(speech_like, SR, "sk", "en-US-AriaNeural", None)
    except AssertionError:
        pass
    passed = stt.calls == 1
    ok = ok and passed
    print(f"  {'ok ' if passed else 'CHYBA'} reč prejde do STT: volaní {stt.calls}")

    print("VYSLEDOK:", "OK" if ok else "CHYBA")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

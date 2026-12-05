"""Test filtra halucinácií podľa energie výpovede.

    .venv\\Scripts\\python.exe -E -s tools/halluc_test.py

1. jednotkové prípady (text + energia),
2. hlasno povedané „Ďakujem" sa musí preložiť (nie je halucinácia),
3. to isté potichu (gain 0,02) sa musí zahodiť.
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

import numpy as np                       # noqa: E402

from core import devices as dv           # noqa: E402
from core import tts as tts_mod          # noqa: E402
from core.filters import is_hallucination  # noqa: E402
from core.pipeline import VoicePipeline   # noqa: E402


def unit_cases() -> bool:
    cases = [
        ("Ďakujem.", 0.0006, 0.0001, True),        # ticho -> halucinácia
        ("Thank you for your attention.", 0.002, 0.0002, True),
        ("Ďakujem.", 0.25, 0.03, False),           # naozaj povedané
        ("Dobrý deň, potrebujeme posunúť stretnutie.", 0.2, 0.02, False),
        ("S.", 0.3, 0.03, True),                   # úlomok
        ("It's", 0.3, 0.03, True),
        ("Áno.", 0.2, 0.02, False),                # krátka, ale zmysluplná odpoveď
    ]
    ok = True
    for text, peak, rms, expected in cases:
        got = is_hallucination(text, peak=peak, rms=rms)
        mark = "ok " if got == expected else "CHYBA"
        if got != expected:
            ok = False
        print(f"  {mark} {text[:40]:42} peak={peak:.4f} -> {'zahodiť' if got else 'nechať'}")
    return ok


def play_case(gain: float, label: str) -> None:
    """Pustí 'Ďakujem.' do reproduktorov a spracuje ho ako výpoveď."""
    spk = next(d for d in dv.outputs() if "Speakers" in d.name and d.hostapi == "Windows WASAPI")
    outs = dv.outputs()
    if not outs:
        print("(na stroji nie je výstup - test sa nedá spustiť)")
        return 0
    # test meria VAD/filter, nie konkrétny headset - vezmi ľubovoľný WASAPI výstup
    hp = next((d for d in outs if d.hostapi == "Windows WASAPI"), outs[0])
    mp3 = tts_mod.synthesize("Ďakujem.", "sk-SK-LukasNeural")
    audio, sr = tts_mod.decode(mp3)
    scaled = np.clip(audio * gain, -1.0, 1.0)
    tts_mod.play(scaled, sr, spk.index, gain=1.0)   # prehratie do slúchadiel nie je potrebné

    peak = float(np.abs(scaled).max())
    res = VoicePipeline().process(scaled, sr, "sk", "en-US-AriaNeural", hp.index,
                                  play_audio=False)
    print(f"  {label}: peak {peak:.4f} -> text={res.text!r} preklad={res.translation!r} "
          f"{res.warnings}")
    return res


def main() -> int:
    print("1) jednotkové prípady")
    ok1 = unit_cases()

    print("\n2) hlasno (gain 0,9) - musí prejsť")
    loud = play_case(0.9, "hlasno")
    print("\n3) potichu (gain 0,02) - musí sa zahodiť")
    quiet = play_case(0.02, "potichu")

    ok = ok1 and bool(loud.translation) and not quiet.translation
    print("\nVYSLEDOK:", "OK" if ok else "SKONTROLUJ")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

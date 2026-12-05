"""Selektívny test celého reťazca bez mikrofónu.

Vyrobí slovenskú vetu cez Edge TTS, pustí ju cez STT -> preklad -> TTS
a vypíše, čo z toho vyšlo. Tým sa overí každé rozhranie (Groq, DeepSeek,
Edge TTS, dekódovanie MP3) bez toho, aby musel niekto hovoriť do mikrofónu.

    runtime\\python.exe selftest.py
    runtime\\python.exe selftest.py --play          # aj prehratie na výstup
    runtime\\python.exe selftest.py --text "..." --src sk --voice en-US-AriaNeural
"""
from __future__ import annotations

import argparse
import sys
try:  # konzola Windows je cp1250 a padá na znakoch ako "→"
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from core import devices as dev_mod          # noqa: E402
from core import tts as tts_mod              # noqa: E402
from core.pipeline import VoicePipeline      # noqa: E402
from core.settings import VOICES, api_key, load_env   # noqa: E402

DEFAULT_TEXT = {
    "sk": "Dobrý deň, počuješ ma dobre? Skúsime to zajtra o tretej poobede.",
    "en": "Hello, can you hear me clearly? Let's try it tomorrow at three.",
    "de": "Guten Tag, können Sie mich gut hören? Versuchen wir es morgen um drei.",
    "cs": "Dobrý den, slyšíte mě dobře? Zkusíme to zítra ve tři.",
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default="sk", choices=["sk", "en", "de", "cs"])
    ap.add_argument("--voice", default="en-US-AriaNeural")
    ap.add_argument("--text", default=None, help="veta, ktorú má STT prepísať")
    ap.add_argument("--play", action="store_true", help="prehrať výsledok na výstup")
    ap.add_argument("--out-device", type=int, default=None)
    args = ap.parse_args()

    load_env()
    problems = []
    if not api_key("GROQ_API_KEY"):
        problems.append("chýba GROQ_API_KEY")
    if not api_key("DEEPSEEK_API_KEY"):
        problems.append("chýba DEEPSEEK_API_KEY")
    print("kľúče:", "OK" if not problems else ", ".join(problems))

    ins, outs = dev_mod.inputs(), dev_mod.outputs()
    print(f"zariadenia: {len(ins)} vstupov, {len(outs)} výstupov")
    for d in ins[:3]:
        print("   in ", d.index, d.label())
    for d in outs[:3]:
        print("   out", d.index, d.label())

    text = args.text or DEFAULT_TEXT[args.src]
    voice_in = VOICES[args.src][0][0]
    print(f"\n1) syntetizujem vstup ({voice_in}): {text}")
    mp3 = tts_mod.synthesize(text, voice_in)
    audio, sr = tts_mod.decode(mp3)
    print(f"   {len(audio) / sr:.2f} s, {sr} Hz, {len(mp3)} B MP3")

    print("\n2) reťazec STT -> preklad -> TTS")
    pipeline = VoicePipeline()

    def emit(stage: str, msg: str) -> None:
        print(f"   [{stage}] {msg}")

    out_idx = args.out_device
    if args.play and out_idx is None and outs:
        out_idx = outs[0].index
    res = pipeline.process(audio, sr, args.src, args.voice, out_idx,
                           emit=emit, play_audio=args.play)

    print("\n=== VÝSLEDOK ===")
    print("prepis     :", res.text or "-")
    print("preklad    :", res.translation or "-")
    print(f"trvanie    : {res.duration:.2f} s  STT {res.t_stt:.2f}s  MT {res.t_mt:.2f}s  TTS {res.t_tts:.2f}s")
    if res.warnings:
        print("problémy   :", "; ".join(res.warnings))

    # varovania nie sú zlyhanie: „stratil som číslo, opravil som" je úspech.
    # Zlyhanie je prázdny prepis alebo prázdny preklad.
    ok = bool(res.text) and bool(res.translation)
    if res.warnings:
        print("(varovania vyššie - nie sú dôvod na CHYBA)")
    print("\nVYSLEDOK:", "OK" if ok else "CHYBA")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

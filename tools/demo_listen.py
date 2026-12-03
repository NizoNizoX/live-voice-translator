"""Ukážka režimu počúvania bez GUI: anglické vety -> slovenský hlas.

Pustí zadané vety do CABLE Input (to, čo by hral Teams), appka ich zachytí
z CABLE Output, preloží do slovenčiny a prehrá do zvoleného výstupu.

    .venv\\Scripts\\python.exe tools\\demo_listen.py
    .venv\\Scripts\\python.exe tools\\demo_listen.py --out-device 19 --pause 1.0
"""
from __future__ import annotations

import argparse
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
try:  # konzola Windows je cp1250 a padá na znakoch ako "→"
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core import devices as dev_mod            # noqa: E402
from core import tts as tts_mod                # noqa: E402
from core.listen import Listener               # noqa: E402
from core.pipeline import VoicePipeline        # noqa: E402

SENTENCES = [
    "Hello, can you hear me? This is a quick test of the translator.",
    "The meeting is moved to Friday at three in the afternoon.",
]


def find(kind: str, name: str, hostapi: str = "Windows WASAPI"):
    pool = dev_mod.inputs() if kind == "input" else dev_mod.outputs()
    for d in pool:
        if name.lower() in d.name.lower() and d.hostapi == hostapi:
            return d
    for d in pool:
        if name.lower() in d.name.lower():
            return d
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cable", default="CABLE Input")
    ap.add_argument("--capture", default="CABLE Output")
    ap.add_argument("--out-device", type=int, default=None, help="index výstupu do slúchadiel")
    ap.add_argument("--voice", default="sk-SK-LukasNeural")
    ap.add_argument("--pause", type=float, default=0.9, help="pauza medzi vetami")
    ap.add_argument("--gain", type=float, default=0.8)
    args = ap.parse_args()

    loud = find("output", args.cable)
    cap = find("input", args.capture)
    out = next((d for d in dev_mod.outputs() if d.index == args.out_device), None) \
        if args.out_device is not None else find("output", "headphones")
    if not (loud and cap and out):
        print("zariadenia sa nenašli:", loud, cap, out)
        return 2
    print(f"kábel  : {loud.label()}")
    print(f"počúvam: {cap.label()}")
    print(f"hrám ti: {out.label()}  (hlas {args.voice})\n")

    listener = Listener(cap.index)
    pipeline = VoicePipeline()
    done: list = []

    def on_utterance(utt) -> None:
        print(f"→ výpoveď {utt.duration:.1f} s, prevod…", flush=True)
        res = pipeline.process(utt.audio, utt.samplerate, "en", args.voice, out.index,
                               emit=lambda s, t: print(f"   [{s}] {t}", flush=True))
        done.append(res)

    thread = threading.Thread(target=lambda: listener.run(on_utterance), daemon=True)
    thread.start()
    time.sleep(0.5)

    for i, sentence in enumerate(SENTENCES, 1):
        mp3 = tts_mod.synthesize(sentence, "en-US-AndrewNeural")
        speech, sr = tts_mod.decode(mp3)
        print(f"[{i}/{len(SENTENCES)}] hovor hovorí: {sentence}", flush=True)
        tts_mod.play(speech, sr, loud.index, gain=args.gain)
        time.sleep(args.pause)

    print("\nčakám na dobehnutie posledného prekladu…")
    for _ in range(60):
        time.sleep(0.5)
        if len(done) >= len(SENTENCES):
            break
    listener.stop()
    thread.join(timeout=2)

    print("\n=== VÝSLEDOK ===")
    for i, res in enumerate(done, 1):
        print(f"{i}. EN: {res.text}")
        print(f"   SK: {res.translation}   (MT {res.t_mt:.2f}s, TTS {res.t_tts:.2f}s)")
    print(f"\npreložených výpovedí: {len(done)}/{len(SENTENCES)}")
    return 0 if len(done) == len(SENTENCES) else 1


if __name__ == "__main__":
    sys.exit(main())

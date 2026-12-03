"""Test celého reťazca cez skutočné zvukové zariadenia (slučka).

Prehrá slovenskú vetu do reproduktorov, súčasne ju nahrá zo zadaného
vstupu (typicky "Stereo Mix" alebo virtuálny kábel), prepíše, preloží
a prehrá na výstup. Overuje teda to, čo selftest obchádza: reálny vstup
zo zvukovej karty a reálny výstup na zariadenie.

    runtime\\python.exe tools\\loopback_test.py --capture "Stereo Mix" --play-to "Speakers"
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np                        # noqa: E402
import sounddevice as sd                   # noqa: E402

from core import devices as dev_mod        # noqa: E402
from core import tts as tts_mod            # noqa: E402
from core.pipeline import VoicePipeline    # noqa: E402
from core.settings import load_env         # noqa: E402

SENTENCE = "Dobrý deň, toto je test slučky. Skúsime to zajtra o tretej poobede."


def pick(kind: str, needle: str):
    pool = dev_mod.inputs() if kind == "input" else dev_mod.outputs()
    for d in pool:
        if needle.lower() in d.name.lower():
            return d
    return dev_mod.pick(pool, "")


def capture(device_index: int, seconds: float, samplerate: int, channels: int) -> np.ndarray:
    frames: list[np.ndarray] = []
    with sd.InputStream(device=device_index, channels=channels, samplerate=samplerate,
                        dtype="float32", callback=lambda i, f, t, s: frames.append(i.copy())):
        time.sleep(seconds)
    if not frames:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(frames, axis=0).mean(axis=1).astype(np.float32)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--capture", default="Stereo Mix", help="časť názvu vstupu")
    ap.add_argument("--play-to", default="Speakers", help="časť názvu výstupu pre pôvodnú vetu")
    ap.add_argument("--out", default="", help="výstup pre preklad (default: rovnaký ako --play-to)")
    ap.add_argument("--voice", default="en-US-AriaNeural")
    ap.add_argument("--gain", type=float, default=0.35, help="hlasitosť prehratej vety (0-1)")
    args = ap.parse_args()

    load_env()
    src_dev = pick("input", args.capture)
    loud = pick("output", args.play_to)
    out_dev = pick("output", args.out) if args.out else loud
    if not src_dev or not loud:
        print("zariadenia sa nenašli")
        return 2
    print(f"zachytenie : {src_dev.label()}")
    print(f"prehratie  : {loud.label()}  (gain {args.gain})")
    print(f"výsledok   : {out_dev.label()}")

    mp3 = tts_mod.synthesize(SENTENCE, "sk-SK-LukasNeural")
    speech, sr = tts_mod.decode(mp3)
    sampled = None
    for channels in (1, 2):
        try:
            sd.check_input_settings(device=src_dev.index, samplerate=src_dev.default_sr,
                                    channels=channels, dtype="float32")
        except Exception:
            continue
        print(f"\n1) hrám vetu {len(speech) / sr:.1f} s a nahrávam ju ({channels} kanál)")
        grabbed = []

        def collect(indata, n, t, status):
            grabbed.append(indata.copy())

        stream = sd.InputStream(device=src_dev.index, channels=channels,
                                samplerate=src_dev.default_sr, dtype="float32", callback=collect)
        stream.start()
        try:
            tts_mod.play(speech, sr, loud.index, gain=args.gain)
        finally:
            time.sleep(0.3)
            stream.stop()
            stream.close()
        audio = (np.concatenate(grabbed, axis=0).mean(axis=1).astype(np.float32)
                 if grabbed else np.zeros(0, dtype=np.float32))
        peak = float(np.abs(audio).max()) if len(audio) else 0.0
        print(f"   zachytené {len(audio) / src_dev.default_sr:.2f} s, peak {peak:.4f}")
        if peak > 0.002:
            sampled = (audio, src_dev.default_sr)
            break
        print("   príliš ticho, skúšam iný počet kanálov")

    if sampled is None:
        print("\nZachytený zvuk je ticho - vstup nie je prepojený s výstupom "
              "(Stereo Mix vypnutý, alebo hrá iné zariadenie).")
        return 1

    print("\n2) STT -> preklad -> TTS")
    pipe = VoicePipeline()
    res = pipe.process(sampled[0], sampled[1], "sk", args.voice, out_dev.index,
                       emit=lambda stage, text: print(f"   [{stage}] {text}"))
    print("\n=== VÝSLEDOK ===")
    print("prepis   :", res.text or "-")
    print("preklad  :", res.translation or "-")
    if res.warnings:
        print("problémy :", "; ".join(res.warnings))
    ok = bool(res.translation) and not res.warnings
    print("\nVYSLEDOK:", "OK" if ok else "CHYBA")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

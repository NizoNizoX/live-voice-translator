"""Nahrávka z mikrofónu do WAV + štatistika, aby bolo vidieť, či je v nej reč.

    runtime\\python.exe tools\\mic_record.py --seconds 8 --device "Headset" --rate 16000
    runtime\\python.exe tools\\mic_record.py --seconds 8 --rate 48000 --out mic48.wav

Vypíše RMS/peak po polsekundových oknách, podiel ticha a dominantnú frekvenciu.
Súbor nechá ležať (default v %TEMP%), takže sa dá pustiť do Whisperu aj ručne.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np                        # noqa: E402
import sounddevice as sd                   # noqa: E402
import soundfile as sf                     # noqa: E402

from core import devices as dev_mod        # noqa: E402
from core import tts as tts_mod            # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--device", default="Headset")
    ap.add_argument("--seconds", type=float, default=8.0)
    ap.add_argument("--rate", type=int, default=0, help="0 = default zariadenia")
    ap.add_argument("--out", default="")
    ap.add_argument("--no-beep", action="store_true", help="bez tónu na začiatku a konci")
    ap.add_argument("--beep-device", type=int, default=None,
                    help="index výstupu pre tón (default: systémový výstup)")
    args = ap.parse_args()

    pool = dev_mod.inputs()
    want = [d for d in pool if args.device.lower() in d.name.lower()]
    dev = dev_mod.pick(want, want[0].name, "") if want else dev_mod.pick(pool, "")
    if dev is None:
        print("vstup sa nenašiel")
        return 2
    sr = args.rate or dev.default_sr
    out = Path(args.out) if args.out else Path(os.environ.get("TEMP", ".")) / f"mic_{sr}.wav"

    print(f"zariadenie: {dev.label()}  rate {sr} Hz  ({args.seconds:.0f} s)", flush=True)
    beep_dev = args.beep_device if args.beep_device is not None else None
    frames: list[np.ndarray] = []
    try:
        with sd.InputStream(device=dev.index, channels=1, samplerate=sr, dtype="float32",
                            callback=lambda i, f, t, s: frames.append(i.copy())):
            if not args.no_beep:
                tts_mod.beep(beep_dev, 990.0, 140)
            print("HOVOR TERAZ…", flush=True)
            time.sleep(args.seconds)
            if not args.no_beep:
                tts_mod.beep(beep_dev, 660.0, 200)
                print("STOP – nahrávanie skončilo.", flush=True)
    except Exception as exc:
        print("stream zlyhal:", exc)
        return 1
    if not frames:
        print("žiadne vzorky")
        return 1

    audio = np.concatenate(frames).reshape(-1)
    sf.write(str(out), audio, sr)
    peak = float(np.abs(audio).max())
    rms = float(np.sqrt(np.mean(audio ** 2)))
    print(f"uložené: {out}  ({len(audio) / sr:.2f} s, peak {peak:.4f}, rms {rms:.5f})")

    win = int(sr * 0.5)
    starts = [float(np.sqrt(np.mean(audio[i:i + win] ** 2))) for i in range(0, len(audio) - win, win)]
    if starts:
        print("rms po 0,5 s:", " ".join(f"{v:.4f}" for v in starts))
        loud = sum(1 for v in starts if v > 0.01)
        print(f"hlasných okien: {loud}/{len(starts)}   ticho: {100 * (1 - loud / len(starts)):.0f} %")

    spec = np.abs(np.fft.rfft(audio * np.hanning(len(audio))))
    freq = np.fft.rfftfreq(len(audio), 1 / sr)
    band = spec[(freq > 80) & (freq < 4000)]
    if band.size:
        dom = float(freq[(freq > 80) & (freq < 4000)][int(np.argmax(band))])
        centroid = float(np.sum(freq[(freq > 80) & (freq < 4000)] * band) / np.sum(band))
        print(f"dominantná frekvencia: {dom:.0f} Hz, ťažisko spektra: {centroid:.0f} Hz")
        print("  (reč má ťažisko 300-1000 Hz; ploché vysoko = šum)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

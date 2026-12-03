"""Živé úrovne viacerých vstupov naraz - rozhodne, ktorý mikrofón naozaj sníma.

    runtime\\python.exe tools\\mic_levels.py --seconds 40
    runtime\\python.exe tools\\mic_levels.py --seconds 20 --devices "Headset" "Stereo Mix"

Každú sekundu vypíše peak pre každý vstup, takže stačí raz povedať vetu
a hneď je vidieť, ktoré zariadenie reaguje.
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


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=30.0)
    ap.add_argument("--devices", nargs="*", default=["Headset", "Stereo Mix", "Microphone"])
    args = ap.parse_args()

    chosen = []
    seen = set()
    for needle in args.devices:
        for d in dev_mod.inputs():
            if needle.lower() in d.name.lower() and d.hostapi in ("Windows DirectSound", "Windows WASAPI", "Windows WDM-KS"):
                key = (d.name, d.hostapi)
                if key in seen:
                    continue
                seen.add(key)
                chosen.append(d)

    streams = []
    for d in chosen:
        try:
            st = sd.InputStream(device=d.index, channels=1, samplerate=d.default_sr,
                                dtype="float32", blocksize=int(d.default_sr * 0.1))
            st.start()
            streams.append((d, st, 0.0))
        except Exception as exc:
            print(f"  {d.label()}: neotvoril sa ({str(exc)[:60]})")

    if not streams:
        print("žiadny vstup sa neotvoril")
        return 1

    print("meriam:", " | ".join(d.label() for d, _, _ in streams))
    print("HOVOR TERAZ…", flush=True)
    deadline = time.time() + args.seconds
    while time.time() < deadline:
        time.sleep(1.0)
        row = []
        for i, (d, st, _) in enumerate(streams):
            try:
                block, _ = st.read(int(d.default_sr * 0.5))
                peak = float(np.abs(block).max())
            except Exception:
                peak = -1.0
            row.append(f"{d.name[:22]:22} [{d.hostapi.split()[-1][:10]:10}] {peak:.4f}")
        print(f"{max(0, int(deadline - time.time())):>3}s | " + " | ".join(row), flush=True)

    for _, st, _ in streams:
        try:
            st.stop()
            st.close()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())

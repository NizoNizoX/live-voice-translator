"""Diagnostika mikrofónov: stav endpointu, mute, úroveň a skutočný signál.

    runtime\\python.exe tools\\mic_diag.py
    runtime\\python.exe tools\\mic_diag.py --unmute "LAMAX" --level 85

Bez argumentov len číta. S `--unmute` odmutuje a nastaví úroveň na všetkých
vstupoch, ktorých názov obsahuje zadaný text (Windows API, nie registry).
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
from pycaw.pycaw import AudioUtilities     # noqa: E402

from core import devices as dev_mod        # noqa: E402


def endpoints() -> list[dict]:
    rows = []
    for dev in AudioUtilities.GetAllDevices():
        is_capture = "{0.0.1." in dev.id
        mute = None
        level = None
        try:
            vol = dev.EndpointVolume
            mute = bool(vol.GetMute())
            level = round(float(vol.GetMasterVolumeLevelScalar()) * 100, 0)
        except Exception:
            pass
        rows.append({
            "capture": is_capture,
            "name": dev.FriendlyName,
            "state": str(dev.state).split(".")[-1],
            "mute": mute,
            "level": level,
            "dev": dev,
        })
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--unmute", default="", help="časť názvu vstupu, ktorý odmutovať")
    ap.add_argument("--level", type=int, default=0, help="úroveň 0-100")
    ap.add_argument("--seconds", type=float, default=1.8)
    args = ap.parse_args()

    rows = endpoints()
    print("=== Windows audio endpointy ===")
    for r in rows:
        if not r["capture"]:
            continue
        print(f"  [vstup] {r['state']:<9} mute={str(r['mute']):<5} level={r['level']}%  {r['name']}")

    if args.unmute:
        print(f"\n=== odmutujem vstupy s '{args.unmute}' ===")
        for r in rows:
            if not r["capture"] or args.unmute.lower() not in r["name"].lower():
                continue
            try:
                vol = r["dev"].EndpointVolume
                vol.SetMute(0, None)
                if args.level:
                    vol.SetMasterVolumeLevelScalar(args.level / 100.0, None)
                state_now = str(r["dev"].state).split(".")[-1]
                print(f"  {r['name']}: mute={bool(vol.GetMute())} "
                      f"level={round(float(vol.GetMasterVolumeLevelScalar()) * 100)}% "
                      f"state={state_now}")
            except Exception as exc:
                print(f"  {r['name']}: zlyhalo ({exc})")

    print("\n=== meranie signálu cez sounddevice ===")
    for d in dev_mod.inputs():
        for sr in (16000, d.default_sr):
            frames: list[np.ndarray] = []
            try:
                with sd.InputStream(device=d.index, channels=1, samplerate=sr,
                                    dtype="float32",
                                    callback=lambda i, f, t, s: frames.append(i.copy())):
                    time.sleep(args.seconds)
            except Exception as exc:
                print(f"  {d.index:>3} {d.label():<48} sr={sr:<6} ERR {str(exc)[:60]}")
                break
            if not frames:
                print(f"  {d.index:>3} {d.label():<48} sr={sr:<6} žiadne vzorky")
                continue
            audio = np.concatenate(frames).reshape(-1)
            peak = float(np.abs(audio).max())
            rms = float(np.sqrt(np.mean(audio ** 2)))
            flag = "TICHO" if peak < 0.002 else "signál"
            print(f"  {d.index:>3} {d.label():<48} sr={sr:<6} peak={peak:.4f} rms={rms:.5f} {flag}")
            break
    return 0


if __name__ == "__main__":
    sys.exit(main())

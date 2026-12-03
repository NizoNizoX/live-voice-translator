"""Preverenie mikrofónu: počká na reč, zachytí ju a nechá prepísať.

Hodí sa, keď niekto povie „mikrofón ide / nejde": namiesto hádania z peaku
v tichu počká na skutočnú reč, zapíše ju a pustí cez Groq Whisper.

    runtime\\python.exe tools\\mic_check.py                    # čaká 30 s na reč
    runtime\\python.exe tools\\mic_check.py --device "Headset" --timeout 60
    runtime\\python.exe tools\\mic_check.py --no-stt           # len meranie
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
from core.settings import load_env         # noqa: E402

BLOCK = 0.05          # 50 ms okno
SPEECH_PEAK = 0.01    # nad týmto to berieme ako reč
SILENCE_END = 1.0     # po takejto pauze nahrávanie končí
PRE_ROLL = 0.30       # koľko zvuku pred prvým slovom si necháme


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--device", default="Headset", help="časť názvu vstupu")
    ap.add_argument("--any-api", action="store_true", help="skús všetky host API zariadenia")
    ap.add_argument("--timeout", type=float, default=30.0, help="ako dlho čakať na reč")
    ap.add_argument("--max", type=float, default=15.0, help="max. dĺžka nahrávky")
    ap.add_argument("--no-stt", action="store_true")
    ap.add_argument("--no-beep", action="store_true", help="bez tónov (inak pípne pri reči a na konci)")
    ap.add_argument("--beep-device", type=int, default=None)
    args = ap.parse_args()

    load_env()
    pool = dev_mod.inputs()
    candidates = [d for d in pool if args.device.lower() in d.name.lower()] or [dev_mod.pick(pool, "")]
    if args.any_api:
        pass
    else:
        candidates = [dev_mod.pick(candidates, candidates[0].name, "")] if candidates else []

    for dev in candidates:
        print(f"zariadenie: {dev.label()}  (sr {dev.default_sr})")
        sr = dev.default_sr
        stream = sd.InputStream(device=dev.index, channels=1, samplerate=sr,
                                dtype="float32", blocksize=int(sr * BLOCK))
        stream.start()
        print(f"čakám na reč (max {args.timeout:.0f} s) – hovor prosím…", flush=True)
        buffer: list[np.ndarray] = []
        speech_started = False
        quiet_since = None
        loud_peak = 0.0
        t0 = time.time()
        try:
            while time.time() - t0 < args.timeout:
                block, _ = stream.read(int(sr * BLOCK))
                mono = block.reshape(-1)
                peak = float(np.abs(mono).max())
                loud_peak = max(loud_peak, peak)
                buffer.append(mono.copy())
                keep = int(PRE_ROLL / BLOCK)
                if len(buffer) > keep + 1:
                    buffer = buffer[-int(args.max / BLOCK) - keep:]
                if peak >= SPEECH_PEAK and not speech_started:
                    speech_started = True
                    if not args.no_beep:
                        tts_mod.beep(args.beep_device, 990.0, 140)
                    print(f"  reč zaznamenaná (peak {peak:.3f}), nahrávam…", flush=True)
                if speech_started:
                    # prah ticha relatívne k najhlasnejšiemu oknu: mikrofón na 90 %
                    # má šumové dno, na ktoré pevná hranica 0,004 nestačí
                    floor = max(0.008, 0.2 * loud_peak)
                    quiet_since = time.time() if peak < floor else None
                    if quiet_since and time.time() - quiet_since > SILENCE_END:
                        break
                    if sum(len(b) for b in buffer) / sr > args.max:
                        break
        finally:
            stream.stop()
            stream.close()

        audio = np.concatenate(buffer).reshape(-1) if buffer else np.zeros(0, np.float32)
        dur = len(audio) / sr
        peak = float(np.abs(audio).max()) if len(audio) else 0.0
        if speech_started and not args.no_beep:
            tts_mod.beep(args.beep_device, 660.0, 200)
        print(f"zachytené: {dur:.2f} s, peak {peak:.4f}")
        if not speech_started:
            print("  ŽIADNA REČ: mikrofón je stlmený, vypnutý alebo Bluetooth nevypol HFP režim.")
            continue
        if args.no_stt:
            return 0
        from core.pipeline import VoicePipeline
        res = VoicePipeline().process(audio, sr, "sk", "en-US-AriaNeural", None,
                                      emit=lambda s, t: print(f"  [{s}] {t}"),
                                      play_audio=False)
        print("\n=== VÝSLEDOK ===")
        print("prepis  :", res.text or "-")
        print("preklad :", res.translation or "-")
        if res.warnings:
            print("problémy:", "; ".join(res.warnings))
        return 0 if res.text else 1
    return 1


if __name__ == "__main__":
    sys.exit(main())

"""Meranie latencie TTS: kedy je prvý zvuk k dispozícii.

Zmeria tri časy pre tú istú vetu:
  t1 = prvý chunk z edge-tts (potenciál streamovaného prehrávania)
  t2 = celé MP3 + dekódovanie (čo robí appka dnes)
  t3 = reálne spustenie prehrávania

Rozdiel (t2 - t1) je presne to, čo streamované prehrávanie ušetrí.

    .venv\\Scripts\\python.exe -E -s tools/tts_latency_test.py
"""
from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

import edge_tts                                  # noqa: E402
import sounddevice as sd                         # noqa: E402

from core import tts                             # noqa: E402

SENTENCE = ("Dobrý deň, potrebujeme presunúť stretnutie na piatok popoludní, "
            "pretože ráno máme kontrolu na stavbe.")
VOICE = "sk-SK-LukasNeural"


async def first_chunk() -> tuple[float, int]:
    """Čas do prvého audio chunku a koľko bajtov prišlo ako prvých."""
    t0 = time.perf_counter()
    comm = edge_tts.Communicate(SENTENCE, VOICE)
    first = 0.0
    first_len = 0
    async for chunk in comm.stream():
        if chunk["type"] == "audio":
            if not first:
                first = time.perf_counter() - t0
                first_len = len(chunk["data"])
    return first, first_len


def main() -> int:
    print(f"veta: {len(SENTENCE)} znakov, hlas {VOICE}\n")

    t_first, first_len = asyncio.run(first_chunk())
    print(f"t1 prvý chunk z edge-tts      : {t_first:5.2f} s  ({first_len} B)")

    t0 = time.perf_counter()
    mp3 = tts.synthesize(SENTENCE, VOICE)
    audio, sr = tts.decode(mp3)
    t_full = time.perf_counter() - t0
    dur = len(audio) / sr
    print(f"t2 celé MP3 + dekódovanie     : {t_full:5.2f} s  ({dur:.2f} s zvuku)")

    t0 = time.perf_counter()
    tts.play(audio, sr, None)
    t_play = time.perf_counter() - t0
    print(f"t3 prehratie celej vety       : {t_play:5.2f} s")

    print(f"\ndnes: prvý zvuk po {t_full + t_play:5.2f} s od začiatku syntézy")
    print(f"so streamovaním by to bolo ~{t_first + 0.3:5.2f} s "
          f"(prvý chunk + 0,3 s prebuffer)")
    print(f"úspora na začiatku prehratia  : {max(0.0, t_full - t_first - 0.3):5.2f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())

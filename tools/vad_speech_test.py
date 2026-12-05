"""Test: reč z loopbacku prejde VAD-om a preloží sa, šum sa zahodí.

    .venv\\Scripts\\python.exe -E -s tools/vad_speech_test.py
"""
from __future__ import annotations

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

from core import devices as dv          # noqa: E402
from core import loopback as lb         # noqa: E402
from core import tts as tts_mod         # noqa: E402
from core.listen import Listener        # noqa: E402
from core.pipeline import VoicePipeline  # noqa: E402
from core.settings import LISTEN_PRESETS  # noqa: E402


def main() -> int:
    spk = next(d for d in dv.outputs() if "Speakers" in d.name and d.hostapi == "Windows WASAPI")
    outs = dv.outputs()
    if not outs:
        print("(na stroji nie je výstup - test sa nedá spustiť)")
        return 0
    # test meria VAD/filter, nie konkrétny headset - vezmi ľubovoľný WASAPI výstup
    hp = next((d for d in outs if d.hostapi == "Windows WASAPI"), outs[0])
    listener = Listener(source=lb.LoopbackStream("Speakers (Realtek(R) Audio)"),
                        **LISTEN_PRESETS["fast"])
    pipe = VoicePipeline()
    results = []

    def on_utterance(u) -> None:
        print(f"  výpoveď {u.duration:.2f} s, peak {u.peak:.3f}", flush=True)
        r = pipe.process(u.audio, u.samplerate, "en", "sk-SK-LukasNeural", hp.index,
                         play_audio=False,
                         emit=lambda s, t: print(f"    [{s}] {t}", flush=True)
                         if s in ("stt", "mt", "warn", "error") else None)
        results.append(r)

    thread = threading.Thread(target=lambda: listener.run(on_utterance), daemon=True)
    thread.start()
    time.sleep(0.7)

    print("1) ticho 3 s (nesmie dať žiadnu výpoveď)", flush=True)
    time.sleep(3.0)

    print("2) reč: EN veta do reproduktorov", flush=True)
    mp3 = tts_mod.synthesize("The client wants the contract signed before the end of the week.",
                             "en-US-AndrewNeural")
    audio, sr = tts_mod.decode(mp3)
    tts_mod.play(audio, sr, spk.index, gain=0.7)
    time.sleep(1.5)

    listener.stop()
    thread.join(timeout=2)
    print(f"\nvýsledkov: {len(results)}")
    for r in results:
        print("  EN:", r.text or "-", "| SK:", r.translation or "-", "|", r.warnings or "")
    ok = len(results) == 1 and bool(results[0].translation)
    print("VYSLEDOK:", "OK" if ok else "SKONTROLUJ")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

"""Test na duplicitné spracovanie po reštarte kanála (nález z code review).

Kanál sa reštartuje pri každej zmene comba alebo prepnutí bypassu. Ak starý
worker prežije a začne ťahať z novej fronty, jedna veta sa preloží dvakrát.

    .venv\\Scripts\\python.exe -E -s tools/restart_storm_test.py

Očakáva sa práve 1 výsledok, nie 2 a viac.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core import devices as dv            # noqa: E402
from core import tts as tts_mod           # noqa: E402
from core.pipeline import VoicePipeline    # noqa: E402
from core.settings import LISTEN_PRESETS   # noqa: E402
import windows_gui                         # noqa: E402

EN = "The contract is ready for signature, please confirm the date."


def main() -> int:
    spk = next(d for d in dv.outputs() if "Speakers" in d.name and d.hostapi == "Windows WASAPI")
    outs = dv.outputs()
    if not outs:
        print("(na stroji nie je výstup - test sa nedá spustiť)")
        return 0
    # ľubovoľný výstup: test meria reštarty kanálov, nie konkrétny headset
    hp = next((d for d in outs if d.hostapi == "Windows WASAPI"), outs[0])

    results: list = []

    def emit(payload) -> None:
        if payload[0] == "result":
            results.append(payload[2])
            print(f"  výsledok #{len(results)}: {(payload[2].translation or '-')[:60]}")

    runner = windows_gui.ChannelRunner("test", VoicePipeline(), emit,
                                       lambda text, color: print("   log:", text))
    runner.configure(("loopback", "Speakers (Realtek(R) Audio)"), "en", "sk-SK-LukasNeural",
                     hp.index, LISTEN_PRESETS["fast"], bypass=False)

    print("štartujem kanál 3x za sebou (simulácia zmeny comba)")
    for i in range(3):
        runner.start()
        time.sleep(0.3)
    print("aktívne vlákna:", sum(1 for t in (runner.thread, runner.worker) if t and t.is_alive()))

    time.sleep(1.0)
    print("púšťam jednu vetu")
    mp3 = tts_mod.synthesize(EN, "en-US-AndrewNeural")
    audio, sr = tts_mod.decode(mp3)
    tts_mod.play(audio, sr, spk.index, gain=0.7)

    deadline = time.time() + 25
    while time.time() < deadline and not results:
        time.sleep(0.5)
    time.sleep(3.0)          # čas na prípadné duplicitné spracovanie
    runner.stop()

    texts = [r.translation for r in results if r.translation]
    duplicates = len(texts) != len(set(texts))
    print(f"\nvýsledkov: {len(results)} (VAD môže vetu rozdeliť na viac častí)")
    print("texty:", texts)
    ok = bool(texts) and not duplicates and len(texts) <= 3
    print("VYSLEDOK:", "OK" if ok else ("DUPLICITY" if duplicates else "SKONTROLUJ"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

"""Dialógový test: celý rozhovor cez reťazec, bez mikrofónu a slúchadiel.

Princíp (každá replika):
    text (SK) --TTS--> [audio = Mic1] --STT--> prepis --preklad--> EN
              --TTS(EN)--> [audio = čo sa prehrá strane 2]
              --(vstup Mic2)--> [STT] --preklad--> SK --TTS(SK)--> [audio späť]
              --STT--> čo prvý hovorca naozaj dostal

Porovnáva sa posledný text s pôvodnou replikou. Test nemeria hardvér, ale
spracovanie: kde sa reč cestou tam a späť pokazí.

    .venv\\Scripts\\python.exe -E -s tools/dialog_test.py
"""
from __future__ import annotations

import json
import sys
import time
from difflib import SequenceMatcher
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core import tts as TTS                                   # noqa: E402
from core.filters import normalise                            # noqa: E402
from core.stt import STTEngine                                # noqa: E402
from core.translate import DeepSeekTranslator                 # noqa: E402

VOICE_SK = "sk-SK-LukasNeural"
VOICE_EN = "en-US-AriaNeural"

#: bežný rozhovor dvoch ľudí; strieda sa strana 1 (SK) a strana 2 (EN)
DIALOG = [
    ("sk", "Ahoj, počuješ ma dobre?"),
    ("en", "Hello, I hear you clearly, how are you?"),
    ("sk", "Dobre, ďakujem. Volám ťa kvôli termínu dodávky."),
    ("en", "Understood. The delivery is planned for Friday morning."),
    ("sk", "To je problém, potrebujeme to už vo štvrtok."),
    ("en", "Thursday is possible, but the price will be five percent higher."),
    ("sk", "Súhlasím, pošli mi to prosím písomne."),
    ("en", "I will send you the confirmation within an hour. Goodbye."),
]

LANG_VOICE = {"sk": VOICE_SK, "en": VOICE_EN}
LANG_MT = {"sk": "en", "en": "sk"}          # do akého jazyka prekladať


def similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, normalise(a), normalise(b)).ratio()


def one_direction(stt: STTEngine, mt: DeepSeekTranslator, text: str, src: str,
                  res: dict) -> str:
    """Replika prejde kanálom k protistrane a jej odpoveďou späť.

    Vracia text, ktorý na konci dostane pôvodný hovorca.
    """
    tgt = LANG_MT[src]
    t0 = time.perf_counter()
    mp3 = TTS.synthesize(text, LANG_VOICE[src])        # „čo prišlo do Mic1"
    audio, sr = TTS.decode(mp3)
    res["t_tts_in"] = round(time.perf_counter() - t0, 2)

    t0 = time.perf_counter()
    heard = stt.transcribe(audio, sr, language=src)     # STT strany 1
    res["t_stt1"] = round(time.perf_counter() - t0, 2)
    res["stt1"] = heard

    t0 = time.perf_counter()
    res["mt1"] = mt.translate(heard, src, tgt)          # preklad k protistrane
    res["t_mt1"] = round(time.perf_counter() - t0, 2)

    t0 = time.perf_counter()
    mp3b = TTS.synthesize(res["mt1"], LANG_VOICE[tgt])  # „čo sa prehrá strane 2"
    audio2, sr2 = TTS.decode(mp3b)
    res["t_tts2"] = round(time.perf_counter() - t0, 2)

    t0 = time.perf_counter()
    heard2 = stt.transcribe(audio2, sr2, language=tgt)  # STT protistrany
    res["t_stt2"] = round(time.perf_counter() - t0, 2)
    res["stt2"] = heard2

    t0 = time.perf_counter()
    res["mt2"] = mt.translate(heard2, tgt, src)          # preklad späť
    res["t_mt2"] = round(time.perf_counter() - t0, 2)

    t0 = time.perf_counter()
    mp3c = TTS.synthesize(res["mt2"], LANG_VOICE[src])   # prehratie hovorcovi
    audio3, sr3 = TTS.decode(mp3c)
    res["t_tts3"] = round(time.perf_counter() - t0, 2)

    t0 = time.perf_counter()
    res["final"] = stt.transcribe(audio3, sr3, language=src)  # čo naozaj počuje
    res["t_stt3"] = round(time.perf_counter() - t0, 2)
    return res["final"]


def verdict(sim: float) -> str:
    if sim >= 0.92:
        return "OK"
    if sim >= 0.55:
        return "odchýlka"
    return "ROZBITÉ"


def main() -> int:
    stt = STTEngine(provider="groq")
    mt = DeepSeekTranslator()
    rows = []
    t_start = time.perf_counter()

    print(f"dialóg: {len(DIALOG)} replík, smery sk<->en\n")
    for i, (lang, text) in enumerate(DIALOG, 1):
        res: dict = {}
        final = one_direction(stt, mt, text, lang, res)
        sim = similarity(text, final)
        rows.append({"i": i, "lang": lang, "orig": text, **res,
                     "similarity": round(sim, 3), "verdict": verdict(sim)})
        print(f"{i}. [{lang.upper()}] {text}")
        print(f"   STT1   : {res.get('stt1', '')}")
        print(f"   preklad: {res.get('mt1', '')}")
        print(f"   STT2   : {res.get('stt2', '')}")
        print(f"   späť   : {res.get('mt2', '')}")
        print(f"   STT3   : {final}")
        print(f"   -> zhoda {sim:.0%}  {verdict(sim)}\n")

    spent = time.perf_counter() - t_start
    ok = sum(1 for r in rows if r["verdict"] == "OK")
    drift = sum(1 for r in rows if r["verdict"] == "odchýlka")
    broken = sum(1 for r in rows if r["verdict"] == "ROZBITÉ")
    worst = sorted(rows, key=lambda r: r["similarity"])[:3]

    print("=" * 60)
    print(f"repliky: {len(rows)} | OK {ok} | odchýlka {drift} | rozbité {broken}")
    print(f"čas: {spent:.0f} s, priemer na repliku {spent/len(rows):.1f} s")
    print("najhoršie:")
    for r in worst:
        print(f"  {r['i']}. ({r['similarity']:.0%}) {r['orig']}  ->  {r['final']}")

    out = ROOT / "dialog_test_result.json"
    out.write_text(json.dumps({"rows": rows, "seconds": round(spent, 1)},
                              ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"výsledok: {out.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

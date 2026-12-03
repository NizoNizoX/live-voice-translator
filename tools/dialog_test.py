"""Dialógový test: celý rozhovor cez reťazec, bez mikrofónu a slúchadiel.

Princíp (každá replika):
    text (SK) --TTS--> [audio = Mic1] --STT--> prepis --preklad--> EN
              --TTS(EN)--> [audio = čo sa prehrá strane 2]
              --(vstup Mic2)--> [STT] --preklad--> SK --TTS(SK)--> [audio späť]
              --STT--> čo prvý hovorca naozaj dostal

Hodnotí sa dvakrát:
  1. kontrolór (core.verify) - čísla, dni, mesiace, negácia,
  2. LLM sudca - či zostal význam (parafráza nie je chyba).

    .venv\\Scripts\\python.exe -E -s tools/dialog_test.py --runs 3
"""
from __future__ import annotations

import argparse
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

import requests                                               # noqa: E402

from core import tts as TTS                                   # noqa: E402
from core.context import DialogueContext                       # noqa: E402
from core.filters import normalise                            # noqa: E402
from core.settings import api_key                              # noqa: E402
from core.stt import RateLimited, STTEngine                   # noqa: E402
from core.translate import DeepSeekTranslator                 # noqa: E402
from core.verify import check as verify_check                  # noqa: E402

#: reálne neurónové hlasy Edge TTS - rôzne pohlavie, prízvuk, farba.
#: Rotácia je súčasť testu: STT musí zvládnuť aj hlas, ktorý nepočul prvýkrát.
VOICE_POOL = {
    "sk": ["sk-SK-LukasNeural", "sk-SK-ViktoriaNeural"],
    "en": ["en-US-AriaNeural", "en-US-GuyNeural", "en-GB-RyanNeural",
           "en-GB-SoniaNeural", "en-AU-NatashaNeural", "en-IN-NeerjaNeural",
           "en-CA-LiamNeural", "en-IE-ConnorNeural"],
}
VOICE_SK = VOICE_POOL["sk"][0]
VOICE_EN = VOICE_POOL["en"][0]
LANG_VOICE = {"sk": VOICE_SK, "en": VOICE_EN}
LANG_MT = {"sk": "en", "en": "sk"}

DIALOGUES = {
    "bezny": [
        ("sk", "Ahoj, počuješ ma dobre?"),
        ("en", "Hello, I hear you clearly, how are you?"),
        ("sk", "Dobre, ďakujem. Volám ťa kvôli termínu dodávky."),
        ("en", "Understood. The delivery is planned for Friday morning."),
        ("sk", "To je problém, potrebujeme to už vo štvrtok."),
        ("en", "Thursday is possible, but the price will be five percent higher."),
        ("sk", "Súhlasím, pošli mi to prosím písomne."),
        ("en", "I will send you the confirmation within an hour. Goodbye."),
    ],
    # zámerne ťažšie: čísla, dni, negácia, mená, zámená, krátke odpovede
    "tvrdsi": [
        ("sk", "Dobrý deň, tu Novák z firmy Kovostroj."),
        ("en", "Good morning. We cannot deliver fifty units by the tenth of March."),
        ("sk", "To je problém, zmluva hovorí o pätnástom marci."),
        ("en", "I know, but two machines are still broken."),
        ("sk", "Nemôžeme prijať meškanie, máme pokutu 2000 eur za deň."),
        ("en", "I understand. We can send thirty units on Friday and the rest on Monday."),
        ("sk", "Dobre, súhlasím. Pošli to prosím na môj e-mail."),
        ("en", "No problem. I will confirm it today before five o'clock."),
    ],
    # slávne filmové repliky: idiomatické, štylizované, so slovnou hračkou.
    # Preklad tu nesmie byť doslovný a pritom nesmie stratiť význam.
    "film": [
        ("en", "I'm going to make him an offer he can't refuse."),
        ("sk", "To neznie dobre. Čo ak to odmietne?"),
        ("en", "There is no spoon."),
        ("sk", "Nerozumiem, aká lyžička?"),
        ("en", "Do, or do not. There is no try."),
        ("sk", "Dobre, skúsim to. Ale neviem, či to stihnem do piatka."),
        ("en", "Houston, we have a problem."),
        ("sk", "To je mierne povedané. Máme 2000 litrov paliva a dve minúty."),
        ("en", "Life is like a box of chocolates. You never know what you're going to get."),
        ("sk", "To je pekné. Ale my potrebujeme plán, nie filozofiu."),
        ("en", "I'll be back."),
        ("sk", "Dobre. Zavolaj mi, keď budeš mať potvrdenie."),
    ],
}

JUDGE_PROMPT = (
    "Si sudca kvality prekladu v hovorenom dialógu. Porovnaj pôvodnú vetu a vetu, "
    "ktorá sa vrátila po ceste tam a späť cez dva preklady a dve syntézy.\n"
    "Odpovedz PRESNE v tvare:\n"
    "VERDIKT: OK | POSUN | ROZBITÉ\n"
    "DÔVOD: jedna veta\n"
    "OK = význam, čísla aj referencia zostali (parafráza je v poriadku).\n"
    "POSUN = význam sa mierne zmenil alebo sa stratila časť (číslo, meno, zámeno).\n"
    "ROZBITÉ = iný význam, nezmysel alebo prázdna veta."
)


def judge(orig: str, final: str) -> tuple[str, str]:
    key = api_key("DEEPSEEK_API_KEY")
    if not key or not (final or "").strip():
        return ("ROZBITÉ", "prázdna odpoveď")
    payload = {
        "model": "deepseek-chat",
        "messages": [
            {"role": "system", "content": JUDGE_PROMPT},
            {"role": "user", "content": f"<povodne>\n{orig}\n</povodne>\n"
                                        f"<vratilo_sa>\n{final}\n</vratilo_sa>"},
        ],
        "temperature": 0.0,
        "max_tokens": 120,
    }
    try:
        r = requests.post("https://api.deepseek.com/v1/chat/completions",
                          headers={"Authorization": f"Bearer {key}",
                                   "Content-Type": "application/json"},
                          json=payload, timeout=25)
        text = r.json()["choices"][0]["message"]["content"] or ""
    except Exception as exc:
        return ("NEVIEM", str(exc)[:60])
    verdict = "NEVIEM"
    for token in ("ROZBITÉ", "POSUN", "OK"):
        if token in text.upper():
            verdict = token
            break
    reason = ""
    for line in text.splitlines():
        if line.upper().startswith("DÔVOD"):
            reason = line.split(":", 1)[-1].strip()
    return verdict, reason


def add_noise(audio, snr_db: float):
    """Pridá šum tak, aby reč bola o `snr_db` dB nad šumom (ako v miestnosti)."""
    import numpy as np
    a = np.asarray(audio, dtype=np.float32).reshape(-1)
    if snr_db <= 0 or a.size == 0:
        return a
    signal_power = float(np.mean(a ** 2)) or 1e-9
    noise_power = signal_power / (10 ** (snr_db / 10.0))
    noise = np.random.normal(0.0, noise_power ** 0.5, a.size).astype(np.float32)
    return (a + noise).astype(np.float32)


def stt_safe(stt: STTEngine, audio, sr: int, lang: str, tries: int = 4) -> str:
    """STT s čakaním na limit: test nemá padať na kvóte Groqu.

    Free tier má 20 požiadaviek za minútu a jedna replika ich spotrebuje tri.
    Namiesto pádu sa počká, kým sa bucket uvoľní - meria sa kvalita, nie kvóta.
    """
    for attempt in range(tries):
        try:
            return stt.transcribe(audio, sr, language=lang)
        except RateLimited as exc:
            if attempt == tries - 1:
                raise
            wait = 5.0 * (attempt + 1)
            print(f"      (limit STT: {exc} - čakám {wait:.0f} s)")
            time.sleep(wait)
    return ""


def similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, normalise(a), normalise(b)).ratio()


def one_direction(stt: STTEngine, mt: DeepSeekTranslator, text: str, src: str,
                  res: dict, ctx: DialogueContext | None = None,
                  noise_db: float = 0.0, rate: str = "+0%",
                  voices: dict | None = None) -> str:
    """Replika prejde k protistrane a späť; vráti text, ktorý dostane hovorca."""
    tgt = LANG_MT[src]
    src_voice = (voices or LANG_VOICE).get(src, LANG_VOICE[src])
    tgt_voice = (voices or LANG_VOICE).get(tgt, LANG_VOICE[tgt])
    res["voice_in"] = src_voice
    res["voice_out"] = tgt_voice
    t0 = time.perf_counter()
    mp3 = TTS.synthesize(text, src_voice, rate=rate)         # „čo prišlo do Mic1"
    audio, sr = TTS.decode(mp3)
    audio = add_noise(audio, noise_db)                        # šum miestnosti
    res["t_tts_in"] = round(time.perf_counter() - t0, 2)

    heard = stt_safe(stt, audio, sr, src)                # STT strany 1
    res["stt1"] = heard

    if ctx is not None:
        ctx.add(src, heard)                              # originálny prepis do pamäti

    history = ctx.history() if ctx is not None else ""
    res["mt1"] = mt.translate(heard, src, tgt, history=history)

    mp3b = TTS.synthesize(res["mt1"], tgt_voice, rate=rate)  # čo sa prehrá strane 2
    audio2, sr2 = TTS.decode(mp3b)
    audio2 = add_noise(audio2, noise_db)

    heard2 = stt_safe(stt, audio2, sr2, tgt)             # STT protistrany
    res["stt2"] = heard2

    res["mt2"] = mt.translate(heard2, tgt, src,
                              history=ctx.history() if ctx is not None else "")

    mp3c = TTS.synthesize(res["mt2"], src_voice, rate=rate)  # prehratie hovorcovi
    audio3, sr3 = TTS.decode(mp3c)
    audio3 = add_noise(audio3, noise_db)

    res["final"] = stt_safe(stt, audio3, sr3, src)
    return res["final"]


def run_dialogue(name: str, turns, runs: int, noise_db: float = 0.0,
                 rate: str = "+0%", rotate_voices: bool = True) -> list[dict]:
    # limit berieme z konfigurácie: platený Developer tier má 400/min, takže
    # test nemá dôvod čakať; čakanie ostáva len ako záchranná brzda pri 429
    from core.settings import load_config
    limit = int(load_config().get("stt_max_per_minute", 120))
    stt = STTEngine(provider="groq", max_per_minute=limit)
    mt = DeepSeekTranslator()
    out: list[dict] = []
    for run in range(1, runs + 1):
        ctx = DialogueContext()
        print(f"\n### {name} — beh {run}/{runs}")
        for i, (lang, text) in enumerate(turns, 1):
            res: dict = {}
            voices = None
            if rotate_voices:
                voices = {lg: pool[i % len(pool)] for lg, pool in VOICE_POOL.items()}
            final = one_direction(stt, mt, text, lang, res, ctx=ctx,
                                  noise_db=noise_db, rate=rate, voices=voices)
            sim = similarity(text, final)
            v, reason = judge(text, final)
            # round-trip sa vracia do TOHO ISTÉHO jazyka, preto sa dni a mesiace
            # musia porovnávať v pôvodnom jazyku, nie v cieľovom
            losses = verify_check(text, final, lang, lang)
            # strata, ktorú vidí kontrolór, je tvrdá chyba aj keď sudca povie OK
            if losses and v == "OK":
                v, reason = "POSUN", "kontrolór: " + ", ".join(losses)
            row = {"dialogue": name, "run": run, "i": i, "lang": lang, "orig": text,
                   "similarity": round(sim, 3), "judge": v, "reason": reason,
                   "losses": losses, **res}
            out.append(row)
            mark = {"OK": "ok ", "POSUN": "posun", "ROZBITÉ": "ROZBITÉ"}.get(v, v)
            print(f" {i}. [{lang.upper()}] {text}")
            print(f"    -> {final}")
            voices = f" [{res.get('voice_in', '')}->{res.get('voice_out', '')}]" if rotate_voices else ""
            print(f"    {mark} | zhoda {sim:.0%} | straty: {losses or '—'}{voices} | {reason}")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dialogue", default="both", choices=["both", *DIALOGUES])
    ap.add_argument("--runs", type=int, default=2)
    ap.add_argument("--no-rotate", action="store_true",
                    help="nepoužívaj rotáciu hlasov (jeden hlas na jazyk)")
    ap.add_argument("--noise", type=float, default=0.0,
                    help="SNR v dB: šum v 'mikrofóne' (napr. 12 = bežná miestnosť)")
    ap.add_argument("--rate", default="+0%",
                    help="rýchlosť reči pre TTS, napr. +15%% (uponáhľaný hovorca)")
    ap.add_argument("--out", default="dialog_test_result.json")
    args = ap.parse_args()

    names = list(DIALOGUES) if args.dialogue == "both" else [args.dialogue]
    t0 = time.perf_counter()
    rows: list[dict] = []
    for name in names:
        rows += run_dialogue(name, DIALOGUES[name], args.runs,
                             noise_db=args.noise, rate=args.rate,
                             rotate_voices=not args.no_rotate)
    spent = time.perf_counter() - t0

    total = len(rows)
    ok = sum(1 for r in rows if r["judge"] == "OK")
    drift = sum(1 for r in rows if r["judge"] == "POSUN")
    broken = total - ok - drift
    with_loss = [r for r in rows if r["losses"]]

    print("\n" + "=" * 64)
    print(f"výpovedí: {total} | OK {ok} | posun {drift} | rozbité {broken} "
          f"| so stratou {len(with_loss)}")
    print(f"čas: {spent:.0f} s")
    if with_loss:
        print("straty:")
        for r in with_loss:
            print(f"  {r['dialogue']}/{r['run']}.{r['i']}: {', '.join(r['losses'])}")
            print(f"     {r['orig']}")
            print(f"     -> {r['final']}")
    (ROOT / args.out).write_text(
        json.dumps({"rows": rows, "seconds": round(spent, 1)}, ensure_ascii=False, indent=2),
        encoding="utf-8")
    print(f"výsledok: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

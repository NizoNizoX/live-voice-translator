"""Code review appky cez Gemini (Google AI Studio).

Tri režimy:
  --repo        model si súbory stiahne sám cez `url_context` (najmenej tokenov na vstupe)
  --batch X     pošle len jednu dávku súborov (pre modely s malým stropom výstupu)
  (default)     pošle `--bundle` súbor; keď neexistuje, zostaví sa z repa

Odpoveď sa uloží do `--out` (default review_gemini.md).

    .venv\\Scripts\\python.exe -E -s tools/gemini_review.py --repo
    .venv\\Scripts\\python.exe -E -s tools/gemini_review.py --batch audio
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

#: dávky na iteratívny audit (cieľ: vstup < 8k tokenov, aby sa odpoveď vmestila)
BATCHES = {
    "audio": ["core/listen.py", "core/loopback.py", "core/devices.py", "core/dsp.py"],
    "pipeline": ["core/stt.py", "core/translate.py", "core/tts.py",
                 "core/pipeline.py", "core/filters.py"],
    "ui": ["windows_gui.py"],
    "config": ["core/settings.py"],
}

BATCH_PROMPT = """Si senior Python/audio engineer. Robíš cielený audit JEDNEJ dávky
Windows desktop aplikácie (PyQt6 + PortAudio + WASAPI loopback). Nižšie sú len
súbory tejto dávky; riadky majú tvar "NNNN| kód", súbory oddeľuje
"===== FILE: cesta =====".

=== ČO APPKA ROBÍ (kontext) ===
- Dva nezávislé kanály bežia STÁLE, každý = vstup -> STT -> preklad -> TTS -> výstup.
- Kanál 1: mikrofón (SK) -> anglický hlas do virtuálneho kábla (Teams mikrofón).
- Kanál 2: WASAPI loopback reproduktorov (EN) -> slovenský hlas do slúchadiel.
- sounddevice/PortAudio (mikrofón, prehrávanie) + soundcard/Media Foundation (loopback).
- Jediné tlačidlo prepína preklad / púhy presun zvuku (bypass).

=== ZNÁMY ZÁMER (nie je chyba) ===
- sd.play() sa nepoužíva; každé prehratie má vlastný OutputStream.
- VAD podľa peak aj RMS; delenie po 0,35 s ticha.
- Halucinácie Whisperu sa filtrujú podľa energie výpovede.
- Zariadenia sa ukladajú ako (názov, hostAPI), nie index.

=== PRAVIDLÁ ===
- Nevypisuj nezmenený kód ani celé súbory. Žiadne štýlové pripomienky.
- Len reálne chyby správania: zoradené Kritické / Stredné / Nízke.
- Pre každý nález: súbor:riadok + funkcia, príčina (1-2 vety), minimálny diff (max 10 riadkov).
- Ak dávka nemá chyby, napíš presne "Bez nálezov".
- Max 500 slov.

Súbory dávky:
"""

PROMPT = """Si senior Python/audio engineer. Robíš code review Windows desktop aplikácie
(PyQt6 + PortAudio + WASAPI loopback). Nižšie je celý zdroják v jednom súbore:
každý riadok má tvar "NNNN| kód", súbory sú oddelené "===== FILE: cesta =====".

=== ČO APPKA ROBÍ (kontext, neopakuj ho) ===
- Dva nezávislé kanály bežia STÁLE, každý = vstup -> STT -> preklad -> TTS -> výstup.
- Kanál 1: mikrofón (SK) -> anglický hlas do virtuálneho kábla VB-CABLE (Teams mikrofón).
- Kanál 2: WASAPI loopback reproduktorov (EN) -> slovenský hlas do slúchadiel.
- Zvuk: sounddevice/PortAudio (mikrofón, prehrávanie) + soundcard/Media Foundation (loopback).
- Jediné tlačidlo prepína "prekladám" / "len presúvam" (bypass: vstup -> výstup bez STT/TTS).
- Žiadne PTT, žiadne Start/Stop: kanál sa (re)štartuje pri zmene comba.

=== ZNÁMY ZÁMER — NIE JE TO CHYBA ===
- sd.play() sa zámerne nepoužíva (globálny stav); každé prehratie má vlastný OutputStream.
- VAD rozhoduje podľa peak aj RMS s adaptívnym šumovým dnom; delí reč po 0,35 s ticha.
- Halucinácie Whisperu sa filtrujú podľa energie konkrétnej výpovede.
- Groq účtuje min. 10 s na požiadavku; token bucket je nastaviteľný.
- Zariadenia sa ukladajú ako (názov, hostAPI), nie index.
- Loopback namiesto druhého kábla je zámer (druhý kábel je platený).

=== ÚLOHA: nájdi IBA chyby správania, ktoré sa prejavia za behu ===
1. Vlákna a zámky: preteky, zdieľané dáta bez zámku, ukončenie vlákien, deadlock pri stop().
2. PortAudio lifecycle: otváranie/zatváranie streamov, koexistencia, obsadené zariadenie,
   odpojenie Bluetooth headsetu počas behu.
3. soundcard loopback: buffer, podtečenie, blokovanie read(), __exit__, zatvorenie zariadenia.
4. Chybové stavy: výnimka vo vlákne, 429/timeout/None odpovede, prázdne audio, chýbajúci kľúč.
5. Resampling a rate: StreamingResampler (fáza, dĺžky), resample_fft, stereo->mono.
6. Qt: signály z cudzích vlákien, blockSignals, reštart kanála pri zmene comba, closeEvent.
7. Konfigurácia: save_config z viacerých miest, nekonzistentné kľúče, prvé spustenie.
8. Logika: echo_risk a mute_for, prepnutie bypass počas behu, fronta maxsize=8 a drop stratégia.

=== PRAVIDLÁ ODPOVEDE ===
- Bez úvodu, bez chvály, bez opakovania zadania. Žiadne štýlové pripomienky.
- Max 12 nálezov, zoradené podľa dopadu. Formát:
  [KRITICKÉ|VÁŽNE|DROBNÉ] súbor:riadok — čo sa pokazí a za akých okolností
  MINIMÁLNA OPRAVA: diff max 8 riadkov
- Ak si nie si istý správaním knižnice, napíš "OVERIŤ:" a čo treba zmerať.
  Nevymýšľaj API, ktoré v kóde nie je.
- Nepíš, čo je v poriadku. Ak nič vážne nenájdeš, napíš "ŽIADNE VÁŽNE CHYBY".
- Max 700 slov. Neprepisuj celé funkcie. Posledný riadok: PORADIE: 1) … 2) …

Verzie: Python 3.13, PyQt6 6.12, sounddevice 0.5.6, soundcard 0.4.3, numpy 2.5,
edge-tts 6.x, faster-whisper 1.2 (fallback, small int8 CPU).

Tu je kód:
"""


def api_key() -> str:
    for path in (ROOT / ".env", Path(os.path.expanduser("~/AppData/Local/hermes/.env"))):
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("GOOGLE_API_KEY="):
                value = line.split("=", 1)[1].strip().strip('"').strip("'")
                if value:
                    return value
    raise SystemExit("GOOGLE_API_KEY sa nenašiel")


REPO_BASE = "https://raw.githubusercontent.com/NizoNizoX/live-voice-translator/main/"

REPO_PROMPT = """Si senior Python/audio engineer. Repozitár (verejný) si prečítaj SÁM cez
URL - používaj výhradne surové súbory, nie HTML stránky:

{catalog}

Úloha: {task}

Pravidlá:
- Otvor si len súbory, ktoré na odpoveď potrebuješ (max 4).
- Necituj celé súbory; pri náleze uveď súbor:riadok a príčinu v 1-2 vetách.
- Ak je všetko v poriadku, napíš "Bez nálezov".
- Max 350 slov.
"""


def call(model: str, prompt: str, max_tokens: int, thinking: int | None = None,
         level: str | None = None, url_tools: bool = False) -> tuple[str, dict]:
    key = api_key()
    # kľúč patrí do hlavičky: v URL sa dostane do proxy a access logov
    url = (f"https://generativelanguage.googleapis.com/v1beta/models/"
           f"{model}:generateContent")
    generation = {"temperature": 0.1, "maxOutputTokens": max_tokens}
    if level:
        generation["thinkingConfig"] = {"thinkingLevel": level}   # low | medium | high
    elif thinking is not None:
        generation["thinkingConfig"] = {"thinkingBudget": thinking}
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": generation,
    }
    if url_tools:
        body["tools"] = [{"url_context": {}}]        # model si súbory otvorí sám
    request = urllib.request.Request(url, json.dumps(body).encode("utf-8"),
                                     {"Content-Type": "application/json",
                                      "x-goog-api-key": key})
    with urllib.request.urlopen(request, timeout=600) as response:
        data = json.loads(response.read().decode("utf-8"))
    candidate = data["candidates"][0]
    parts = candidate.get("content", {}).get("parts", [])
    text = "\n".join(p.get("text", "") for p in parts).strip()
    urls = [m.get("retrievedUrl") for m in
            (candidate.get("urlContextMetadata", {}) or {}).get("urlMetadata", [])
            if m.get("urlRetrievalStatus", "").endswith("SUCCESS")]
    return text, {"finish": candidate.get("finishReason"),
                  "usage": data.get("usageMetadata", {}), "urls": urls}


#: čo ide do automaticky zostaveného bundlu (poradie = dôležitosť)
BUNDLE_FILES = [
    "core/pipeline.py", "core/listen.py", "core/stt.py", "core/translate.py",
    "core/echo.py", "core/playback.py", "core/verify.py", "core/context.py",
    "core/filters.py", "core/devices.py", "core/naming.py", "core/settings.py",
    "core/tts.py", "core/dsp.py", "core/loopback.py",
    "windows_gui.py", "cli_translator.py",
]


def build_bundle() -> str:
    """Zostaví bundle z živých súborov repa (s číslami riadkov)."""
    parts: list[str] = []
    for rel in BUNDLE_FILES:
        path = ROOT / rel
        if not path.exists():
            continue
        parts.append(f"\n=== {rel} ===")
        for no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            parts.append(f"{no:4d}| {line}")
    return "\n".join(parts)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="gemini-4-hydrogen")
    ap.add_argument("--max-tokens", type=int, default=12000,
                    help="vrátane thinking tokenov")
    ap.add_argument("--thinking", type=int, default=None,
                    help="rozpočet na uvažovanie v tokenoch (0 = vypnuté); ignorované s --level")
    ap.add_argument("--level", default=None, choices=["low", "medium", "high"],
                    help="úroveň uvažovania namiesto tokenového rozpočtu")
    ap.add_argument("--question", default=None,
                    help="voľná otázka bez kódu (architektúra, návrh) - najlacnejší režim")
    ap.add_argument("--repo", action="store_true",
                    help="nechaj model čítať súbory z GitHubu cez url_context")
    ap.add_argument("--ask", default=None,
                    help="otázka pre --repo režim (inak sa použije štandardný audit)")
    ap.add_argument("--batch", choices=sorted(BATCHES), default=None,
                    help="audituj len túto dávku (odporúčané pre carbon)")
    ap.add_argument("--bundle", default=str(ROOT / "review_bundle.txt"))
    ap.add_argument("--out", default=str(ROOT / "review_gemini.md"))
    args = ap.parse_args()

    if args.question:
        prompt = args.question
        print(f"otázka bez kódu: {len(prompt)} znakov")
    elif args.repo:
        rows = []
        for path in sorted(ROOT.glob("*.py")) + sorted((ROOT / "core").glob("*.py")):
            if path.name.startswith("_"):
                continue
            first = ""
            for line in path.read_text(encoding="utf-8").splitlines()[1:8]:
                line = line.strip().strip('"')
                if line and not line.startswith("from") and not line.startswith("import"):
                    first = line[:70]
                    break
            rel = path.relative_to(ROOT).as_posix()
            # celé URL musia byť v prompte doslovne - model si ich sám
            # neposkladá, url_context odmieta konštruované adresy
            rows.append(f"- {REPO_BASE}{rel} ({len(path.read_text(encoding='utf-8').splitlines())} r.) {first}")
        task = args.ask or ("Prejdi architektúru a nájdi najkritickejšie miesta "
                            "(súbežnosť, latencia, uvoľňovanie prostriedkov).")
        prompt = REPO_PROMPT.format(catalog="\n".join(rows), task=task)
        print(f"repo režim: {len(rows)} súborov v katalógu, otázka: {task[:60]}")
    elif args.batch:
        files = BATCHES[args.batch]
        parts = []
        for rel in files:
            lines = (ROOT / rel).read_text(encoding="utf-8").splitlines()
            parts.append(f"===== FILE: {rel} ({len(lines)} lines) =====")
            parts += [f"{i:>4}| {l}" for i, l in enumerate(lines, 1)]
            parts.append("")
        bundle = "\n".join(parts)
        prompt = BATCH_PROMPT + bundle
        print(f"dávka '{args.batch}': {', '.join(files)}")
    else:
        bundle_path = Path(args.bundle)
        if not bundle_path.exists():
            bundle = build_bundle()
            print(f"bundle sa zostavil z repa ({len(bundle)} znakov)")
        else:
            bundle = bundle_path.read_text(encoding="utf-8")
        prompt = PROMPT + bundle
    est = len(prompt) // 4
    cap_out = 32768 if "carbon" in args.model or "argon" in args.model else 65536
    if "carbon" in args.model and est > 12000:
        print(f"POZOR: vstup ~{est//1000}k tokenov; carbon pri takom vstupe míňa celý "
              f"strop {cap_out} na uvažovanie — použi --batch (audio/pipeline/ui/config)")
    print(f"model: {args.model} | uvažovanie: "
          f"{('level ' + args.level) if args.level else ('budget ' + str(args.thinking))}"
          f" | prompt ~{len(prompt)//4} tok")

    started = time.time()
    text, meta = call(args.model, prompt, args.max_tokens, args.thinking, args.level,
                      url_tools=args.repo)
    elapsed = time.time() - started
    usage = meta["usage"]

    if meta.get("urls"):
        print("stiahnuté:", ", ".join(u.rsplit('/', 1)[-1] for u in meta["urls"]))
    print(f"hotovo za {elapsed:.1f}s | finish={meta['finish']} | "
          f"in={usage.get('promptTokenCount')} out={usage.get('candidatesTokenCount')} "
          f"think={usage.get('thoughtsTokenCount')}")

    if text and meta.get("finish") == "MAX_TOKENS":
        # čiastočná odpoveď je lepšia než nič; len upozorni, že je orezaná
        print(f"POZOR: odpoveď orezaná stropom (think={meta.get('usage', {}).get('thoughtsTokenCount')})")

    if not text and meta.get("finish") == "MAX_TOKENS":
        # Thinking tokeny sa rátajú do výstupu. Keď model minie strop na
        # uvažovanie, zvyšovať max-tokens nemá zmysel (strop modelu je nižšie) -
        # treba naopak uvažovanie ZMENŠIŤ, aby ostalo miesto na odpoveď.
        prev = meta.get("usage", {}).get("thoughtsTokenCount") or 0
        smaller = max(1000, int(prev / 2)) if prev else 4000
        print(f"strop výstupu minulý na uvažovanie (think={prev}) — "
              f"skúšam znova s thinkingBudget={smaller}")
        text, meta = call(args.model, prompt, args.max_tokens, smaller, None,
                          url_tools=args.repo)
        print(f"finish={meta['finish']} think={meta.get('usage', {}).get('thoughtsTokenCount')}")

    if not text:
        print("PRÁZDNA ODPOVEĎ aj po zmenšení rozpočtu — použi --batch alebo "
              "--thinking 4000 (celý bundle je pre tento model primalý)")

    Path(args.out).write_text(text, encoding="utf-8")
    print(f"uložené: {args.out} ({len(text)} znakov)")
    print("-" * 60)
    print(text[:2000])
    return 0 if text else 1


if __name__ == "__main__":
    sys.exit(main())

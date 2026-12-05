"""Korpus kontrolóra prekladu: čo NESMIE hlásiť a čo MUSÍ chytiť.

Každý falošný poplach stojí peniaze a pol sekundy navyše: pipeline pri
probléme spustí druhý preklad s pokynom na opravu. Preto je tu oddelený
zoznam „čistých" prípadov — tie musia vrátiť prázdny zoznam.

Bez siete, bez zvuku, bez PyQt6.

    python tools/verify_corpus_test.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core.verify import check                          # noqa: E402

#: (zdroj, cieľ, jazyk zdroja, jazyk cieľa) — správny preklad, žiadny nález
CLEAN: list[tuple[str, str, str, str]] = [
    ("No way.", "That is fine.", "en", "en"),
    ("No rush.", "Nemusíš sa ponáhľať.", "en", "sk"),
    ("No, thanks.", "Nie, ďakujem.", "en", "sk"),
    ("No thanks.", "That is fine.", "en", "en"),
    ("No problem.", "Žiadny problém.", "en", "sk"),
    ("There are 1,200 units", "There are 1200 units", "en", "en"),
    ("Cena je 1 200 eur.", "The price is 1200 euros.", "sk", "en"),
    ("Cena je 1.200,50 eur.", "The price is 1200.50 euros.", "sk", "en"),
    ("It costs 1,200.50 dollars.", "It costs 1200.50 dollars.", "en", "en"),
    ("Mám 1,2,3 kusy.", "I have 1,2,3 pieces.", "sk", "en"),
    ("Dodávka príde v piatok.", "The delivery arrives on Friday.", "sk", "en"),
    ("Máme 2000 litrov paliva a dve minúty.",
     "We have 2000 liters of fuel and two minutes.", "sk", "en"),
]

#: skutočné chyby — výstup musí byť NEPRÁZDNY
MUST_DETECT: list[tuple[str, str, str, str, str]] = [
    ("Máme to v piatok.", "We have it on Monday.", "sk", "en", "zlý deň"),
    ("Nemôžeme to zajtra.", "We can do it tomorrow.", "sk", "en", "stratená negácia"),
    ("Máme 3 dni.", "We have five days.", "sk", "en", "stratené číslo"),
    ("Cena je 1.200 eur.", "The price is agreed.", "sk", "en", "stratené číslo"),
    ("Stretneme sa vo štvrtok.", "We meet in March.", "sk", "en", "zlý mesiac"),
]


def main() -> int:
    bad = 0
    print("### čisté preklady (nesmú hlásiť nič)")
    for src, tgt, sl, tl in CLEAN:
        got = check(src, tgt, sl, tl)
        ok = not got
        bad += not ok
        print(f"  {'ok ' if ok else 'CHYBA'} {got!r:28} | {src!r} -> {tgt!r}")

    print("\n### skutočné chyby (musia sa chytiť)")
    for src, tgt, sl, tl, why in MUST_DETECT:
        got = check(src, tgt, sl, tl)
        ok = bool(got)
        bad += not ok
        print(f"  {'ok ' if ok else 'CHYBA'} {got!r:40} | {why}: {src!r} -> {tgt!r}")

    total = len(CLEAN) + len(MUST_DETECT)
    print(f"\nprípadov: {total} | chýb: {bad}")
    print("VYSLEDOK:", "OK" if bad == 0 else "CHYBA")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

"""Kontrola, či preklad nestratil čísla, dni a negáciu.

    .venv\\Scripts\\python.exe -E -s tools/verify_test.py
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

from core.verify import check, hint


def test_review_items() -> list[str]:
    """Nálezy z review a9b06b8: falošné poplachy, ktoré stoja peniaze."""
    import core.verify as V
    bad: list[str] = []

    def expect(name: str, src: str, tgt: str, src_lang: str, tgt_lang: str,
               want_problems: bool) -> None:
        got = V.check(src, tgt, src_lang, tgt_lang)
        is_bad = bool(got)
        mark = "ok " if is_bad == want_problems else "CHYBA"
        print(f"  {mark} {name}: {got or 'bez nálezov'}")
        if is_bad != want_problems:
            bad.append(name)

    # „No problem" nie je negácia - preklad nesmie hlásiť stratu negácie
    expect("No problem -> Žiadny problém", "No problem, I will send it.",
           "Žiadny problém, pošlem to.", "en", "sk", False)
    # skutočná negácia sa stratiť nesmie
    expect("no -> neposielam", "No, I will not send it.",
           "Áno, pošlem to.", "en", "sk", True)
    # tisícový oddeľovač: 1,200 = 1200
    expect("1,200 vs 1200", "The price is 1,200 euros.",
           "Cena je 1200 eur.", "en", "sk", False)
    expect("1.200 vs 1200", "Cena je 1.200 eur.",
           "The price is 1200 euros.", "sk", "en", False)
    # skutočná strata čísla sa musí chytiť
    expect("stratené číslo", "The price is 1,200 euros.",
           "Cena je dohodnutá.", "en", "sk", True)
    return bad


def main() -> int:
    ok = True
    cases = [
        # (popis, src, tgt, src_lang, tgt_lang, očakávaný počet problémov)
        ("stratený deň (skutočná chyba z testu)",
         "Understood. The delivery is planned for Friday morning.",
         "Rozumiem. Doručenie je naplánované na 5:00.", "en", "sk", 1),
        ("stratené číslo", "Cena bude o 5 % vyššia.", "The price will be higher.", "sk", "en", 1),
        ("obrátená negácia", "Nemôžeme to urobiť.", "We can do it.", "sk", "en", 1),
        ("pribudnutá negácia", "Súhlasím s tým.", "I don't agree with that.", "sk", "en", 1),
        ("správny preklad s dňom", "Pošli mi to v piatok.", "Send it to me on Friday.", "sk", "en", 0),
        ("správny preklad s číslom", "Cena je o 5 % vyššia.", "The price is 5 percent higher.", "en", "sk", 0),
        ("krátka odpoveď", "Súhlasím.", "I agree.", "sk", "en", 0),
        ("mesiac a číslo spolu", "Stretneme sa 3. marca o 14:30.",
         "We will meet on March 3 at 14:30.", "sk", "en", 0),
        # číslo 3 v preklade zostalo, chýba iba mesiac
        ("stratený mesiac", "Stretneme sa 3. marca.", "We will meet at 3.", "sk", "en", 1),
    ]
    for name, src, tgt, sl, tl, expected in cases:
        problems = check(src, tgt, sl, tl)
        good = len(problems) == expected
        ok = ok and good
        print(f"  {'ok ' if good else 'CHYBA'} {name}: {problems or 'bez problému'}")

    print(f"\n  pokyn pre opravu: {hint(['deň „piatok\" chýba'])}")
    print("### nálezy z review a9b06b8")
    bad = test_review_items()

    print("VYSLEDOK:", "OK" if ok else "CHYBA")
    return 0 if ok and not bad else 1


if __name__ == "__main__":
    sys.exit(main())

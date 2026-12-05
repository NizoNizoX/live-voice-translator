"""Potlačenie ozveny: appka nesmie prekladať to, čo sama prehrala.

Scenár z praxe (log 22:10): kanál 2 prehrá „Ďakujem za pozornosť." do slúchadiel,
mikrofón tých istých slúchadiel to zachytí a kanál 1 to preloží ako novú vetu.

    .venv\\Scripts\\python.exe -E -s tools/echo_test.py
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

from core.echo import EchoGuard, RepeatGuard
from core.filters import is_hallucination


def main() -> int:
    ok = True
    g = EchoGuard(window=2.0)

    g.register("Kanál 2", "Ďakujem za pozornosť.")
    cases = [
        ("presná zhoda", "Kanál 1", "Ďakujem za pozornosť.", True),
        ("bez interpunkcie a diakritiky", "Kanál 1", "dakujem za pozornost", True),
        ("skrátená ozvena", "Kanál 1", "Ďakujem", True),
        ("vlastný kanál sa neblokuje", "Kanál 2", "Ďakujem za pozornosť.", False),
        ("iná veta prejde", "Kanál 1", "Musíme to posunúť na piatok.", False),
        ("krátky úlomok sa nerieši", "Kanál 1", "No.", False),
        ("podobná ale iná veta", "Kanál 1", "Ďakujem, že ste prišli.", False),
    ]
    for name, ch, text, expected in cases:
        got = g.is_echo(ch, text)
        flag = "ok " if got == expected else "CHYBA"
        if got != expected:
            ok = False
        print(f"  {flag} {name}: {text!r} -> ozvena={got}")

    # po uplynutí okna sa text už nepovažuje za ozvenu
    g2 = EchoGuard(window=0.3)
    g2.register("Kanál 2", "Ďakujem za pozornosť.")
    time.sleep(0.4)
    expired = not g2.is_echo("Kanál 1", "Ďakujem za pozornosť.")
    print(f"  {'ok ' if expired else 'CHYBA'} po okne už nie je ozvena")
    ok = ok and expired

    # halucinácia na kliku: vysoký peak, ale žiadna súvislá energia
    cases_h = [
        ("klik + známa fráza", "Ďakujem za pozornosť.", 0.080, 0.0020, True),
        ("naozaj povedané ďakujem", "Ďakujem.", 0.150, 0.0500, False),
        ("ticho", "Ďakujem za pozornosť.", 0.001, 0.0002, True),
    ]
    for name, text, peak, rms, expected in cases_h:
        got = is_hallucination(text, peak=peak, rms=rms)
        flag = "ok " if got == expected else "CHYBA"
        if got != expected:
            ok = False
        print(f"  {flag} {name}: zahodiť={got}")

    # slučka: tá istá fráza trikrát po sebe prejde, štvrtá je slučka.
    # Počítajú sa len výpovede, ktoré naozaj prešli do prekladu (`record`),
    # aby zahodené vety neumlčali človeka, ktorý tú istú vetu zopakuje.
    r = RepeatGuard(window=10.0, limit=3)
    seq = []
    for _ in range(4):
        seq.append(r.is_repeat("Kanál 1", "Ďakujem za pozornosť."))
        r.record("Kanál 1", "Ďakujem za pozornosť.")
    print(f"  {'ok ' if seq == [False, False, False, True] else 'CHYBA'} slučka: {seq}")
    ok = ok and seq == [False, False, False, True]

    # zahodené výpovede sa nepočítajú: človek, ktorý vetu zopakuje 5x, prejde
    r2 = RepeatGuard(window=10.0, limit=3)
    dropped = [r2.is_repeat("Kanál 1", "Počujete ma?") for _ in range(6)]
    print(f"  {'ok ' if not any(dropped) else 'CHYBA'} bez record sa neumlčí: {dropped}")
    ok = ok and not any(dropped)

    print("VYSLEDOK:", "OK" if ok else "CHYBA")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

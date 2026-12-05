"""Rozpoznávanie „to isté zariadenie" podľa názvu — akceptačná matica.

Bez PyQt6, bez sounddevice, bez siete: testuje sa čistá funkcia z `core.naming`.

Prečo na tom záleží:
* falošné True → mikrofón sa zbytočne stíši počas prehrávania,
* falošné False → appka prehrá preklad do reproduktora, ktorý jej vlastný
  mikrofón sníma, a prekladá sama seba dookola.

    python tools/same_device_test.py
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

from core.naming import same_device                       # noqa: E402

CASES: list[tuple[str, str, bool, str]] = [
    # --- to isté zariadenie, iný názov host API / endpointu
    ("Speakers (Realtek(R) Audio)", "Speakers (Realtek High Definition Audio)", True,
     "ten istý codec, iný popis"),
    ("Headphones (Jabra Evolve 40)", "Microphone (Jabra Evolve 40)", True,
     "jeden BT headset: reproduktor aj mikrofón"),
    ("Headset (Jabra Evolve 40)", "Headphones (Jabra Evolve 40)", True,
     "headset vs headphones = ten istý kus"),
    ("Microphone (USB Audio)", "Microphone (USB Audio) (WASAPI)", True,
     "koncovka host API"),
    ("Speakers (Realtek(R) Audio)", "Speakers (Realtek(R) Audio)  [Loopback]", True,
     "loopback toho istého výstupu"),

    # --- rôzne zariadenia, ktoré vyzerajú podobne
    ("Speakers (Logitech Z200)", "Speakers (Logitech Z623)", False,
     "iný model tej istej značky"),
    ("Speakers (2- USB Audio Device)", "Speakers (3- USB Audio Device)", False,
     "iný port / prevodník"),
    ("Speakers (Realtek Audio)", "Microphone (Realtek Audio)", False,
     "rôzne konce toho istého codecu"),
    ("Headphones (Bose QC45)", "Headphones (Sony WH-1000XM5)", False,
     "iná značka"),
    ("Speakers (Realtek(R) Audio)", "Headphones (Sony WH-1000XM4)", False,
     "reproduktor vs slúchadlá"),
    ("Microphone (USB Audio)", "Speakers (USB Audio)", False,
     "mikrofón vs reproduktor"),

    # --- triviálne
    ("", "Speakers (Realtek)", False, "prázdny názov"),
    ("CABLE Input (VB-Audio Virtual Cable)", "CABLE Output (VB-Audio Virtual Cable)", False,
     "dva konce virtuálneho kábla sú rôzne zariadenia"),
]


def main() -> int:
    bad = 0
    for a, b, want, why in CASES:
        got = same_device(a, b)
        ok = got == want
        bad += not ok
        print(f"  {'ok ' if ok else 'CHYBA'} {str(got):5} (chceme {str(want):5}) | {a!r} vs {b!r} — {why}")
    print(f"\nprípadov: {len(CASES)} | chýb: {bad}")
    print("VYSLEDOK:", "OK" if bad == 0 else "CHYBA")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

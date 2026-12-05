"""Zoznam zariadení: nič, čo sa nedá otvoriť, sa nesmie dostať do combov.

Na tomto stroji bolo 17 výstupov, z toho 6 cez **Windows WDM-KS**. Všetky
zlyhali pri otvorení:

    Error opening OutputStream: Unanticipated host error [PaErrorCode -9999]:
    'Blocking API not supported yet' [Windows WDM-KS error -9999]

Pozor: `sd.check_output_settings()` na nich vráti **OK** — validácia
parametrov prejde, až otvorenie streamu zlyhá. Preto `--probe` otvára
skutočný stream; bez `--probe` test overuje len to, že sa WDM-KS nedostane
do zoznamu (deterministické, bez hardvéru).

    python tools/devices_list_test.py            # deterministické kontroly
    python tools/devices_list_test.py --probe    # navyše reálne otvorí stream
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

import numpy as np                                          # noqa: E402

from core import devices as dv                              # noqa: E402

bad: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  {'ok ' if cond else 'CHYBA'} {name}{(' | ' + detail) if detail else ''}")
    if not cond:
        bad.append(name)


def probe(devices, kind: str) -> None:
    """Reálne otvorí stream na 50 ms ticha - jediná spoľahlivá kontrola."""
    import sounddevice as sd
    for d in devices:
        try:
            if kind == "output":
                with sd.OutputStream(device=d.index, samplerate=int(d.default_sr),
                                     channels=1, dtype="float32"):
                    pass
            else:
                with sd.InputStream(device=d.index, samplerate=int(d.default_sr),
                                    channels=1, dtype="float32"):
                    pass
            print(f"    ok    {d.hostapi:18} | {d.name[:55]}")
        except Exception as exc:
            msg = str(exc)
            if "busy" in msg.lower() or "unavailable" in msg.lower():
                print(f"    (busy) {d.hostapi:18} | {d.name[:50]} — práve ho používa appka")
                continue
            print(f"    CHYBA {d.hostapi:18} | {d.name[:50]} -> {msg[:70]}")
            bad.append(f"{kind}:{d.name}")


def main() -> int:
    ins, outs = dv.inputs(), dv.outputs()
    print(f"vstupov: {len(ins)} | výstupov: {len(outs)}")

    for kind, items in (("input", ins), ("output", outs)):
        hostile = [d for d in items if d.hostapi in dv.UNUSABLE_HOSTAPIS]
        check(f"{kind}: žiadne nepoužiteľné host API", not hostile,
              ", ".join(d.hostapi for d in hostile))

    empty = [d for d in ins + outs if not d.name.strip() or d.name.strip().endswith("()")]
    check("žiadne zariadenie s prázdnym menom", not empty,
          ", ".join(d.name for d in empty))

    # náhrada za chýbajúce zariadenie nesmie skončiť na nepoužiteľnom
    picked_out = dv.pick(outs, "Neexistujuce zariadenie XYZ", "Windows WASAPI")
    check("pick() nevráti nepoužiteľné zariadenie",
          picked_out is None or picked_out.hostapi not in dv.UNUSABLE_HOSTAPIS,
          f"{picked_out.hostapi} | {picked_out.name}" if picked_out else "None")

    if "--probe" in sys.argv:
        print("\n=== reálne otvorenie streamu ===")
        print("  výstupy:")
        probe(outs, "output")
        print("  vstupy:")
        probe(ins, "input")
    else:
        print("\n(stream sa neotváral; pridaj --probe)")

    print("\nVYSLEDOK:", "OK" if not bad else f"CHYBA ({len(bad)}): {bad}")
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())

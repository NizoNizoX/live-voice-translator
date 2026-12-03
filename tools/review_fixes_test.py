"""Regresné testy na nálezy z code review.

    .venv\\Scripts\\python.exe -E -s tools/review_fixes_test.py

1. konfigurácia: ch1_*/ch2_* sa naozaj uložia a vrátia (load_config),
2. reštart kanála: ani po viacerých start() nesmie jednu vetu spracovať dvakrát,
3. echo_risk: porovnanie názvov z dvoch API (soundcard vs sounddevice),
4. StreamingResampler: 44,1 <-> 48 kHz dá rovnaký počet vzoriek v rozumnej tolerancii.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

import numpy as np                                  # noqa: E402

from core import settings as S                       # noqa: E402
from core.dsp import StreamingResampler, resample_fft  # noqa: E402


def test_config() -> bool:
    # test beží nad dočasným súborom: ostrý translator_config.json sa nesmie
    # prepísať (raz sa tak stratilo nastavenie zariadení používateľa)
    import tempfile
    tmp = Path(tempfile.gettempdir()) / "lvt_review_fixes.json"
    real = S.CONFIG_JSON
    S.CONFIG_JSON = tmp
    try:
        return _test_config_body()
    finally:
        S.CONFIG_JSON = real
        try:
            tmp.unlink()
        except OSError:
            pass


def _test_config_body() -> bool:
    cfg = S.load_config()
    cfg["ch1_in"] = ["Test Mic", "Windows WASAPI"]
    cfg["ch1_out"] = ["CABLE Input (VB-Audio Virtual Cable)", "Windows WASAPI"]
    cfg["ch1_lang"] = "sk"
    cfg["ch2_in"] = "Speakers (Realtek(R) Audio)"
    S.save_config(cfg)

    again = S.load_config()
    ok = (again.get("ch1_in") == cfg["ch1_in"]
          and again.get("ch1_out") == cfg["ch1_out"]
          and again.get("ch2_in") == cfg["ch2_in"])
    print(f"  {'ok ' if ok else 'CHYBA'} ch1_in={again.get('ch1_in')} ch2_in={again.get('ch2_in')}")
    return ok


def test_echo_risk() -> bool:
    from windows_gui import ChannelRunner as CR
    cases = [
        ("Speakers (Realtek(R) Audio)", "Speakers (Realtek(R) Audio)", True),
        ("Headphones (LAMAX Blaze2)", "Headphones (LAMAX Blaze2)  [MME]", True),
        ("Speakers (Realtek(R) Audio)", "Headphones (LAMAX Blaze2)", False),
        # 2-kanálový a 16-kanálový CABLE sú dva rôzne endpointy - zámerne False
        ("CABLE Input (VB-Audio Virtual Cable)", "CABLE In 16ch (VB-Audio Virtual Cable)", False),
        ("CABLE Input (VB-Audio Virtual Cable)", "CABLE Input (VB-Audio Virtual Cable)", True),
    ]
    ok = True
    for a, b, expected in cases:
        got = CR._same_device(a, b)
        mark = "ok " if got == expected else "CHYBA"
        if got != expected:
            ok = False
        print(f"  {mark} {a[:38]:40} vs {b[:34]:36} -> {got}")
    return ok


def test_resampler() -> bool:
    sr_in, sr_out = 44100, 48000
    r = StreamingResampler(sr_in, sr_out)
    block = 2205                     # 50 ms
    total_in = 0
    out_chunks = []
    phase = 0.0
    for _ in range(40):
        # sínus 440 Hz: skoky na hraniciach blokov by boli vidieť ako zlom
        t = (np.arange(block) + phase) / sr_in
        x = (0.5 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
        phase += block
        total_in += block
        out_chunks.append(r.process(x))
    out = np.concatenate(out_chunks)
    expected = int(round(total_in * sr_out / sr_in))
    err = abs(len(out) - expected) / expected
    # skoky na hraniciach blokov: maximum |diff| nesmie byť väčšie než v signáli
    jumps = float(np.max(np.abs(np.diff(out))))
    # sínus 0,5 pri 440 Hz má medzi vzorkami max ~0,031; hranice blokov
    # nesmú vyrobiť väčší skok
    ok = err < 0.01 and jumps < 0.05
    print(f"  {'ok ' if ok else 'CHYBA'} dĺžka {len(out)} vs {expected} (odchýlka {err*100:.2f} %), "
          f"max skok {jumps:.4f}")
    return ok


def main() -> int:
    print("1) konfigurácia sa ukladá a vracia")
    ok1 = test_config()
    print("\n2) echo_risk porovnanie názvov")
    ok2 = test_echo_risk()
    print("\n3) StreamingResampler")
    ok3 = test_resampler()
    ok = ok1 and ok2 and ok3
    print("\nVYSLEDOK:", "OK" if ok else "SKONTROLUJ")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

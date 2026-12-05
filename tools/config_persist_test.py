"""Trvalosť nastavenia zariadení: uložené voľby sa musia obnoviť aj po reštarte.

Kontroluje tri veci:
  1. MainWindow po štarte nastaví do combov presne to, čo je v konfigurácii.
  2. Keď uložené zariadenie nie je pripojené, konfigurácia sa neprepíše náhradou.
  3. Testy nezapisujú do ostrého translator_config.json.

    .venv\\Scripts\\python.exe -E -s tools/config_persist_test.py
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from PyQt6.QtWidgets import QApplication            # noqa: E402

from core import settings as S                      # noqa: E402

REAL = S.CONFIG_JSON


def make_window(tmp_cfg: Path):
    S.CONFIG_JSON = tmp_cfg
    import windows_gui
    win = windows_gui.MainWindow()
    return win


def main() -> int:
    ok = True
    real_before = json.loads(REAL.read_text(encoding="utf-8")) if REAL.exists() else {}

    tmp = Path(tempfile.gettempdir()) / "lvt_persist_test.json"
    # zariadenia sa berú živé z combov appky: loopback je reťazec, mikrofón
    # dvojica (názov, hostAPI). Napevno napísané názvy prestanú po premenovaní
    # headsetu platiť a test padá na niečom inom, než čo meria.
    import windows_gui as GUI
    in_items = GUI.input_items()
    out_items = GUI.output_items()
    # data vstupe: ("dev", index, name, hostapi) alebo ("loopback", nazov)
    loopbacks = [d[1] for _l, d in in_items if d[0] == "loopback"]
    mics = [d for _l, d in in_items if d[0] == "dev"]
    if not loopbacks or not mics or not out_items:
        print("  (na stroji chýba vstup/výstup - test sa nedá spustiť)")
        return 0
    mic = mics[0]
    loop_name = loopbacks[0]
    out_dev = out_items[0][1]
    cable = next((d for _l, d in out_items if "CABLE Input" in str(d[1])), out_dev)
    saved = {
        "ch1_in": [mic[2], mic[3]],
        "ch1_out": [cable[1], cable[2]],
        "ch1_lang": "sk", "ch1_voice": "en-US-AriaNeural",
        "ch2_in": loop_name,
        "ch2_out": [out_dev[1], out_dev[2]],
        "ch2_lang": "en", "ch2_voice": "en-US-AriaNeural",
        "stt_provider": "groq", "bypass": False,
    }
    tmp.write_text(json.dumps(saved, indent=2), encoding="utf-8")

    app = QApplication(sys.argv)
    win = make_window(tmp)
    QApplication.processEvents()

    for key in ("ch1", "ch2"):
        w = win.ui[key]
        got_in = w["in"].currentData()
        got_out = w["out"].currentData()
        exp_in = saved[f"{key}_in"]
        exp_out = saved[f"{key}_out"]
        # vstup: loopback je reťazec, zariadenie dvojica (názov, hostAPI)
        in_ok = (got_in[1] == exp_in) if isinstance(exp_in, str) else \
                (got_in[2] == exp_in[0] and got_in[3] == exp_in[1])
        out_ok = got_out[1] == exp_out[0] and got_out[2] == exp_out[1]
        print(f"  {key}: vstup {'ok ' if in_ok else 'CHYBA'} {got_in[2:4] if not isinstance(exp_in, str) else got_in[1]}")
        print(f"  {key}: výstup {'ok ' if out_ok else 'CHYBA'} {got_out[1:3]}")
        ok = ok and in_ok and out_ok

        lang_ok = w["lang"].currentData() == saved[f"{key}_lang"]
        voice_ok = w["voice"].currentData() == saved[f"{key}_voice"]
        print(f"  {key}: jazyk {'ok' if lang_ok else 'CHYBA'} / hlas {'ok' if voice_ok else 'CHYBA'}")
        ok = ok and lang_ok and voice_ok

    # konfigurácia po štarte nesmie byť prepísaná náhradou
    after = json.loads(tmp.read_text(encoding="utf-8"))
    kept = after.get("ch1_in") == saved["ch1_in"] and after.get("ch1_out") == saved["ch1_out"]
    print(f"  uložená voľba po štarte {'ok' if kept else 'CHYBA (prepísaná)'}")
    ok = ok and kept

    # chýbajúce zariadenie: náhrada v UI, ale config musí zostať
    missing = dict(saved)
    missing["ch1_in"] = ["Neexistujuci Mic", "Windows WASAPI"]
    tmp.write_text(json.dumps(missing, indent=2), encoding="utf-8")
    for runner in win.runners.values():
        runner.stop()
    win.close()
    win2 = make_window(tmp)
    QApplication.processEvents()
    after2 = json.loads(tmp.read_text(encoding="utf-8"))
    held = after2.get("ch1_in") == ["Neexistujuci Mic", "Windows WASAPI"]
    print(f"  chýbajúce zariadenie: uložená voľba {'zachovaná' if held else 'ZAHODENÁ'}")
    ok = ok and held
    for runner in win2.runners.values():
        runner.stop()
    win2.close()

    S.CONFIG_JSON = REAL
    real_after = json.loads(REAL.read_text(encoding="utf-8")) if REAL.exists() else {}
    untouched = real_before == real_after
    print(f"  ostrý config {'nepozmenený' if untouched else 'ZMENENÝ TESTOM'}")
    ok = ok and untouched
    try:
        tmp.unlink()
    except OSError:
        pass

    print("VYSLEDOK:", "OK" if ok else "CHYBA")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

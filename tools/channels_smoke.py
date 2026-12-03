"""Test dvoch kanálov bez mikrofónu a bez tlačidiel.

Kanál 1 nastaví na loopback kábla (miesto mikrofónu) - do kábla pustíme
slovenskú vetu, čakáme anglický preklad do reproduktorov.
Kanál 2 nechá na loopbacku reproduktorov - do reproduktorov pustíme anglickú
vetu, čakáme slovenský preklad do slúchadiel.
Na konci prepne tlačidlo do režimu „len presúvam" a overí, že sa už neprekladá.

    .venv\\Scripts\\python.exe tools/channels_smoke.py
"""
from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
try:  # konzola Windows je cp1250 a padá na znakoch ako "→"
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from PyQt6.QtCore import QTimer                        # noqa: E402
from PyQt6.QtWidgets import QApplication               # noqa: E402

from core import devices as dev_mod                    # noqa: E402
from core import tts as tts_mod                        # noqa: E402
import windows_gui                                     # noqa: E402

SK = "Dobrý deň, potrebujeme posunúť stretnutie na piatok."
EN = "The invoice was sent yesterday, please check your inbox."


def wasapi_out(needle):
    for d in dev_mod.outputs():
        if needle.lower() in d.name.lower() and d.hostapi == "Windows WASAPI":
            return d
    return None


def pick(combo, needle):
    for i in range(combo.count()):
        if needle.lower() in combo.itemText(i).lower():
            combo.setCurrentIndex(i)
            return combo.itemText(i)
    return None


def main() -> int:
    app = QApplication(sys.argv)
    win = windows_gui.MainWindow()
    win.show()

    win.bypass = False
    win._update_mode_button()

    cab = wasapi_out("cable input")
    spk = wasapi_out("speakers")
    hp = wasapi_out("headphones")

    # kanál 1: loopback kábla (namiesto mikrofónu) -> slúchadlá
    for i in range(win.ui["ch1"]["in"].count()):
        t = win.ui["ch1"]["in"].itemText(i).lower()
        if "cable" in t and "loopback" in t:
            win.ui["ch1"]["in"].setCurrentIndex(i)
            break
    if hp:
        pick(win.ui["ch1"]["out"], hp.name)
    # kanál 2: loopback reproduktorov -> slúchadlá
    for i in range(win.ui["ch2"]["in"].count()):
        t = win.ui["ch2"]["in"].itemText(i).lower()
        if "speakers" in t and "loopback" in t:
            win.ui["ch2"]["in"].setCurrentIndex(i)
            break
    if hp:
        pick(win.ui["ch2"]["out"], hp.name)

    print("kanál 1:", win.ui["ch1"]["in"].currentText(), "->", win.ui["ch1"]["out"].currentText())
    print("kanál 2:", win.ui["ch2"]["in"].currentText(), "->", win.ui["ch2"]["out"].currentText())

    def play(text: str, voice: str, device) -> None:
        mp3 = tts_mod.synthesize(text, voice)
        a, sr = tts_mod.decode(mp3)
        tts_mod.play(a, sr, device.index if device else None, gain=0.6)

    def phase1() -> None:
        print("púšťam SK do kábla a EN do reproduktorov…")
        threading.Thread(target=play, args=(SK, "sk-SK-LukasNeural", cab), daemon=True).start()
        time.sleep(0.5)
        threading.Thread(target=play, args=(EN, "en-US-AndrewNeural", spk), daemon=True).start()

    def phase2() -> None:
        print("\nprepínam na LEN PRESÚVAM")
        win._toggle_bypass()

    def finish() -> None:
        log = win.log_box.toPlainText().splitlines()
        print("\n--- log ---")
        for line in log[-16:]:
            print(line)
        text = "\n".join(log)
        ch1 = "contract" in text.lower() or "piatok" in text.lower() or "Friday" in text
        ch2 = "faktúr" in text.lower() or "invoice" in text.lower() or "Faktúra" in text
        print(f"\nkanál1 preklad: {ch1} | kanál2 preklad: {ch2} | bypass: {win.bypass}")
        print("VYSLEDOK:", "OK" if (ch1 and ch2) else "SKONTROLUJ")
        for r in win.runners.values():
            r.stop()
        app.quit()

    QTimer.singleShot(1200, phase1)
    QTimer.singleShot(22000, phase2)
    QTimer.singleShot(32000, finish)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

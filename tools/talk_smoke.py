"""Test: hovorenie do hovoru počas počúvania (tlačidlo v režime počúvania).

Overí tri veci naraz:
1. počúvanie sa spustením hovorenia nezastaví,
2. preklad vlastnej vety sa pošle do zadaného výstupu (kábel),
3. počúvanie po ňom ďalej prekladá zvuk z kábla.

    .venv\\Scripts\\python.exe tools\\talk_smoke.py
"""
from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PyQt6.QtCore import QTimer                       # noqa: E402
from PyQt6.QtWidgets import QApplication              # noqa: E402

from core import devices as dev_mod                   # noqa: E402
from core import tts as tts_mod                       # noqa: E402
import windows_gui                                    # noqa: E402

MY_SLOVAK = "Toto je test mojho hlasu. Pocujes ma dobre?"
CALL_ENGLISH = "The quarterly numbers look better than we expected."


def dev(pool, needle, hostapi="Windows WASAPI"):
    for d in pool:
        if needle.lower() in d.name.lower() and d.hostapi == hostapi:
            return d
    return None


def main() -> int:
    app = QApplication(sys.argv)
    win = windows_gui.MainWindow()
    win.show()

    win.mode_combo.setCurrentIndex(win.mode_combo.findData("listen"))
    cap = dev(dev_mod.inputs(), "CABLE Output")
    spk = dev(dev_mod.outputs(), "Headphones")
    cab = dev(dev_mod.outputs(), "CABLE Input")

    def set_dev(combo, d):
        if not d:
            return
        for i in range(combo.count()):
            if combo.itemData(i) == (d.name, d.hostapi):
                combo.setCurrentIndex(i)
                return

    set_dev(win.listen_in_combo, cap)
    set_dev(win.listen_out_combo, spk)
    set_dev(win.talk_out_combo, cab)
    set_dev(win.talk_mic_combo, dev(dev_mod.inputs(), "Headset"))
    print("počúvam z:", cap.label() if cap else "-")
    print("preklad do:", spk.label() if spk else "-")
    print("hovorím do:", cab.label() if cab else "-")

    def phase1() -> None:
        win.start_listening()
        print("počúvanie:", "beží" if win.listener else "NEBEŽÍ")
        # simuluje stlačenie tlačidla: vezme sa hotová nahrávka vlastnej vety
        def talk() -> None:
            mp3 = tts_mod.synthesize(MY_SLOVAK, "sk-SK-LukasNeural")
            samples, sr = tts_mod.decode(mp3)
            print(f"hovorím {len(samples) / sr:.1f} s -> _talk_work")
            win._talk_work(samples, sr)
        threading.Thread(target=talk, daemon=True).start()

    def phase2() -> None:
        print("počúvanie po hovorení:", "beží" if win.listener else "ZASTAVENÉ")
        # teraz pustí do kábla 'protistranu' a sleduje, či sa ešte prekladá
        def call() -> None:
            mp3 = tts_mod.synthesize(CALL_ENGLISH, "en-US-AndrewNeural")
            samples, sr = tts_mod.decode(mp3)
            tts_mod.play(samples, sr, cab.index if cab else None, gain=0.8)
        threading.Thread(target=call, daemon=True).start()

    def finish() -> None:
        log = win.log_box.toPlainText().splitlines()
        print("\n--- log ---")
        for line in log[-12:]:
            print(line)
        sent = [l for l in log if "[SK]" in l]      # moja veta preložená do EN
        heard = [l for l in log if "[EN]" in l]     # čo prišlo z kábla
        alive = win.listener is not None
        win.stop_listening()
        print(f"\nmoje vety (SK->EN): {len(sent)} | z kábla (EN): {len(heard)} | počúvanie beží: {alive}")
        ok = alive and len(sent) >= 1 and len(heard) >= 1
        print("VYSLEDOK:", "OK" if ok else "SKONTROLUJ")
        app.quit()

    QTimer.singleShot(600, phase1)
    QTimer.singleShot(14000, phase2)
    QTimer.singleShot(26000, finish)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

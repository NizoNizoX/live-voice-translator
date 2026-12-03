"""Test oboch paralelných vetiev naraz, bez mikrofónu a bez kábla.

Vetva 'protistrana': vstup = WASAPI loopback reproduktorov, výstup = slúchadlá.
Vetva 'ja': simulovaná vlastná veta (SK) -> EN do CABLE Input.
Overí, že obe bežia súčasne a navzájom sa nerušia.

    .venv\\Scripts\\python.exe tools/dual_smoke.py
"""
from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PyQt6.QtCore import QTimer                        # noqa: E402
from PyQt6.QtWidgets import QApplication               # noqa: E402

from core import devices as dev_mod                    # noqa: E402
from core import tts as tts_mod                        # noqa: E402
import windows_gui                                     # noqa: E402

ENGLISH = "The client wants the contract signed before the end of the week."
MY_SLOVAK = "Dohodneme sa, ze to podpiseme v piatok."


def wasapi(pool, needle):
    for d in pool:
        if needle.lower() in d.name.lower() and d.hostapi == "Windows WASAPI":
            return d
    return None


def main() -> int:
    app = QApplication(sys.argv)
    win = windows_gui.MainWindow()
    win.show()

    spk = wasapi(dev_mod.outputs(), "Speakers")
    hp = wasapi(dev_mod.outputs(), "Headphones")
    cab = wasapi(dev_mod.outputs(), "CABLE Input")

    # vetva protistrany: loopback reproduktorov -> slúchadlá
    for i in range(win.listen_in_combo.count()):
        if "Loopback" in win.listen_in_combo.itemText(i) and "Speakers" in win.listen_in_combo.itemText(i):
            win.listen_in_combo.setCurrentIndex(i)
            break
    for combo, dev in ((win.listen_out_combo, hp), (win.talk_out_combo, cab),
                       (win.talk_mic_combo, wasapi(dev_mod.inputs(), "Headset"))):
        if not dev:
            continue
        for i in range(combo.count()):
            if combo.itemData(i) == (dev.name, dev.hostapi):
                combo.setCurrentIndex(i)
                break
    print("protistrana: loopback reproduktorov ->", hp.label() if hp else "-")
    print("ja        : headset mic ->", cab.label() if cab else "-")

    def phase1() -> None:
        win.start_listening()
        print("počúvanie:", "beží" if win.listener else "NEBEŽÍ")
        # hovor "z reproduktorov"
        def call() -> None:
            mp3 = tts_mod.synthesize(ENGLISH, "en-US-AndrewNeural")
            a, sr = tts_mod.decode(mp3)
            tts_mod.play(a, sr, spk.index if spk else None, gain=0.6)
        threading.Thread(target=call, daemon=True).start()

    def phase2() -> None:
        # medzitým moja vlastná veta
        def talk() -> None:
            mp3 = tts_mod.synthesize(MY_SLOVAK, "sk-SK-LukasNeural")
            a, sr = tts_mod.decode(mp3)
            print(f"hovorím vlastnú vetu {len(a) / sr:.1f} s")
            win._talk_work(a, sr)
        threading.Thread(target=talk, daemon=True).start()

    def finish() -> None:
        log = win.log_box.toPlainText().splitlines()
        print("\n--- log ---")
        for line in log[-14:]:
            print(line)
        mine = [l for l in log if "Dohodneme" in l or "Podpíšeme" in l or "podpíšeme" in l.lower()]
        heard = [l for l in log if "contract" in l.lower() or "client" in l.lower()]
        alive = win.listener is not None
        win.stop_listening()
        print(f"\nz hovoru: {len(heard)} | moje: {len(mine)} | počúvanie beží: {alive}")
        ok = alive and len(heard) >= 1 and len(mine) >= 1
        print("VYSLEDOK:", "OK" if ok else "SKONTROLUJ")
        app.quit()

    QTimer.singleShot(700, phase1)
    QTimer.singleShot(16000, phase2)
    QTimer.singleShot(30000, finish)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

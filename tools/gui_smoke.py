"""Dymový test GUI: postaví okno, stlačí Space cez QTest, odfotí a overí mikrofón.

    runtime\\python.exe tools\\gui_smoke.py --shot out.png

Prejde reálnu cestu PTT cez Qt event filter (nie volaním metódy priamo),
takže odhalí presne to, čo sa deje pri používaní: fokus, autorepeat,
stavový automat a zachytenie zvuku.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np                                       # noqa: E402
from PyQt6.QtCore import Qt, QTimer                      # noqa: E402
from PyQt6.QtTest import QTest                           # noqa: E402
from PyQt6.QtWidgets import QApplication                 # noqa: E402

from core import devices as dev_mod                      # noqa: E402
import windows_gui                                       # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--shot", default=str(ROOT / "gui_smoke.png"))
    args = ap.parse_args()

    app = QApplication(sys.argv)
    win = windows_gui.MainWindow()
    win.show()

    print("okno:", win.windowTitle(), win.width(), "x", win.height())
    print("vstupy:", win.in_combo.count(), "| výstupy:", win.out_combo.count())
    print("vybraný vstup:", win.in_combo.currentText())
    print("vybraný výstup:", win.out_combo.currentText())
    print("zdrojový jazyk:", win.src_combo.currentData())
    print("hlasov v ponuke:", win.voice_combo.count(), "| vybraný:", win.voice_combo.currentData())
    print("globálna skratka:", "dostupná" if windows_gui._keyboard else "nedostupná")

    # mikrofón: otvor na 1,5 s a zisti, či vôbec niečo príde
    rec = windows_gui.Recorder()
    chosen = dev_mod.pick(dev_mod.inputs(), *win.in_combo.currentData())
    if chosen:
        try:
            sr = rec.open(chosen.index)
            rec.start_capture()
            QTest.qWait(1500)
            audio, sr = rec.stop_capture()
            rec.close()
            peak = float(np.max(np.abs(audio))) if len(audio) else 0.0
            print(f"mikrofón: {chosen.name} @ {sr} Hz, {len(audio) / sr:.2f} s, peak {peak:.4f}")
            if peak < 0.004:
                print("           ^ digitálne ticho: mikrofón je stlmený alebo ho blokuje Windows")
        except Exception as exc:
            print("mikrofón ZLYHAL:", exc)

    def press() -> None:
        win.activateWindow()
        QTest.keyPress(win, Qt.Key.Key_Space)
        print("po stlačení Space: stav =", win.state, "| stopa =", win.recorder.stream is not None)

    def shot_recording() -> None:
        win.grab().save(str(Path(args.shot).with_name("gui_recording.png")))
        print("nahrávanie: úroveň", round(win.recorder.last_peak, 4), "| stav =", win.state)

    def release() -> None:
        QTest.keyRelease(win, Qt.Key.Key_Space)
        print("po pustení Space: stav =", win.state)

    def finish() -> None:
        pix = win.grab()
        pix.save(str(Path(args.shot)))
        print("snímka:", args.shot, pix.width(), "x", pix.height())
        print("zvyšný stav:", win.state, "| log:", win.log_box.toPlainText().splitlines()[-1:])
        rec2 = win.recorder
        try:
            rec2.close()
        except Exception:
            pass
        app.quit()

    QTimer.singleShot(400, press)
    QTimer.singleShot(1400, shot_recording)
    QTimer.singleShot(1800, release)
    QTimer.singleShot(3200, finish)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

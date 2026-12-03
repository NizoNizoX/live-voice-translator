"""Dymový test režimu počúvania hovoru (EN -> SK) cez virtuálny kábel.

Simuluje Teams: pustí anglickú vetu do CABLE Input (to, čo by hral hovor),
appka ju má zachytiť z CABLE Output, preložiť do slovenčiny a prehrať.

    .venv\\Scripts\\python.exe tools\\listen_smoke.py
    .venv\\Scripts\\python.exe tools\\listen_smoke.py --out-device 4   # kam prehrať
"""
from __future__ import annotations

import argparse
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PyQt6.QtCore import QTimer                      # noqa: E402
from PyQt6.QtWidgets import QApplication             # noqa: E402

from core import devices as dev_mod                  # noqa: E402
from core import tts as tts_mod                      # noqa: E402
import windows_gui                                   # noqa: E402

SENTENCES = [
    "Hello, this is the person on the other side of the call.",
    "We need to move the meeting to Friday afternoon, at three.",
]


def find_input(needle: str):
    for d in dev_mod.inputs():
        if needle.lower() in d.name.lower() and d.hostapi == "Windows WASAPI":
            return d
    return None


def find_output(needle: str):
    for d in dev_mod.outputs():
        if needle.lower() in d.name.lower() and d.max_out > 0:
            return d
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cable", default="CABLE Input", help="kam pustiť 'zvuk hovoru'")
    ap.add_argument("--capture", default="CABLE Output", help="odkiaľ má appka počúvať")
    ap.add_argument("--out-device", type=int, default=None)
    args = ap.parse_args()

    app = QApplication(sys.argv)
    win = windows_gui.MainWindow()
    win.show()

    # prepni do režimu počúvania a nastav zariadenia
    idx = win.mode_combo.findData("listen")
    win.mode_combo.setCurrentIndex(idx)

    cap = find_input(args.capture)
    loud = find_output(args.cable)
    outp = dev_mod.outputs()[0] if args.out_device is None else \
        next(d for d in dev_mod.outputs() if d.index == args.out_device)
    if args.out_device is not None:
        outp = next(d for d in dev_mod.outputs() if d.index == args.out_device)
    print("capture:", cap.label() if cap else "NENASIEL")
    print("cable  :", loud.label() if loud else "NENASIEL")
    print("hra mi :", outp.label())

    for combo, dev in ((win.listen_in_combo, cap), (win.listen_out_combo, outp)):
        if dev is None:
            continue
        for i in range(combo.count()):
            if combo.itemData(i) == (dev.name, dev.hostapi):
                combo.setCurrentIndex(i)
                break
    idx = win.listen_voice_combo.findData("sk-SK-LukasNeural")
    if idx >= 0:
        win.listen_voice_combo.setCurrentIndex(idx)

    def play_call_audio() -> None:
        # dve vety tesne za sebou: druhá znie vtedy, keď appka prehráva
        # preklad prvej - tak sa overí, že počas prehrávania neohluchne
        for i, sentence in enumerate(SENTENCES, 1):
            mp3 = tts_mod.synthesize(sentence, "en-US-AndrewNeural")
            speech, sr = tts_mod.decode(mp3)
            print(f"púšťam 'hovor' {i}/{len(SENTENCES)}: {len(speech) / sr:.1f} s")
            tts_mod.play(speech, sr, loud.index if loud else None, gain=0.8)
            time.sleep(0.6)

    def start() -> None:
        win.start_listening()
        print("počúvanie spustené, stav:", win.listener is not None)
        threading.Thread(target=play_call_audio, daemon=True).start()

    def finish() -> None:
        log = win.log_box.toPlainText()
        print("\n--- log (posledných 10 riadkov) ---")
        for line in log.splitlines()[-10:]:
            print(line)
        sk = [l for l in log.splitlines() if "[SK]" in l]
        en = [l for l in log.splitlines() if "[EN]" in l]
        print(f"\nprepisov EN: {len(en)} | prekladov SK: {len(sk)}")
        ok = len(sk) >= len(SENTENCES)
        win.stop_listening()
        print("VYSLEDOK:", "OK" if ok else "SKONTROLUJ (druhá veta sa stratila?)")
        app.quit()

    QTimer.singleShot(600, start)
    QTimer.singleShot(26000, finish)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

"""Kontrola, že kanály sa pri štarte naštartujú práve raz.

Dvojitý štart (refresh_devices + restore + apply_all) znamenal otvorenie
a hneď zatvorenie oboch streamov pri každom spustení.

    .venv\\Scripts\\python.exe -E -s tools/startup_once_test.py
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

from PyQt6.QtWidgets import QApplication      # noqa: E402

import windows_gui                            # noqa: E402


def main() -> int:
    calls: list[str] = []
    original = windows_gui.ChannelRunner.start

    def counting_start(self):
        calls.append(self.name)
        return original(self)

    windows_gui.ChannelRunner.start = counting_start
    app = QApplication(sys.argv)
    win = windows_gui.MainWindow()
    win.show()
    QApplication.processEvents()

    per_channel = {name: calls.count(name) for name in set(calls)}
    print("štarty kanálov pri inicializácii:", per_channel, "spolu:", len(calls))
    for runner in win.runners.values():
        runner.stop()
    ok = len(calls) == 2 and all(v == 1 for v in per_channel.values())
    print("VYSLEDOK:", "OK" if ok else "DVOJITY START")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

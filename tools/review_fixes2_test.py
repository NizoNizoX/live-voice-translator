"""Testy opráv z review a9b06b8 (body 1–4 a 9).

Každý test je napísaný tak, aby na pôvodnom kóde zlyhal:

1. okno ozveny nesmie vypršať skôr, než sa veta prehrá (fronta má zdržanie),
2. rovnaké zariadenie sa musí rozpoznať aj bez prefixu názvu,
3. starý worker nesmie prehrať do novej fronty,
4. ozvena sa nesmie registrovať pre vetu, ktorá sa nikdy neprehrala,
9. `listen_preset` z konfigurácie musí mať vplyv.

    .venv\\Scripts\\python.exe -E -s tools/review_fixes2_test.py
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

import numpy as np                                    # noqa: E402

failures: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  {'ok ' if cond else 'CHYBA'} {name}{(' | ' + detail) if detail else ''}")
    if not cond:
        failures.append(name)


# --- 1) okno ozveny sa ráta od konca prehratia
def test_echo_window() -> None:
    import core.echo as echo_mod
    real = time.monotonic
    clock = [1000.0]
    echo_mod.time.monotonic = lambda: clock[0]        # type: ignore[assignment]
    try:
        g = echo_mod.EchoGuard(window=12.0)
        g.register("K1", "Dobrý deň, počúvate ma?", duration=7.0)
        clock[0] += 15.0                              # veta dohrala, ešte doznieva
        check("ozvena platí 15 s po začatí 7 s vety",
              g.is_echo("K2", "Dobrý deň, počúvate ma?") is True)
        clock[0] += 5.0                               # 20 s > 7 + 12
        check("po 20 s už ozvena neplatí",
              g.is_echo("K2", "Dobrý deň, počúvate ma?") is False)
    finally:
        echo_mod.time.monotonic = real                # type: ignore[assignment]


# --- 2) rovnaké zariadenie bez prefixu
def test_same_device() -> None:
    from windows_gui import ChannelRunner
    same = ChannelRunner._same_device
    check("Realtek(R) vs Realtek High Definition",
          same("Speakers (Realtek(R) Audio)", "Speakers (Realtek High Definition Audio)") is True)
    check("to isté zariadenie s WASAPI navyše",
          same("Microphone (USB Audio)", "Microphone (USB Audio) (WASAPI)") is True)
    check("rôzne zariadenia sa nezlepia",
          same("Speakers (Realtek(R) Audio)", "Headphones (Sony WH-1000XM4)") is False)
    check("mikrofón a repro nie sú to isté",
          same("Microphone (USB Audio)", "Speakers (USB Audio)") is False)


# --- 3) callback prehratia sa viaže na vetu, nie na queue
def test_playback_callback() -> None:
    import core.playback as pb
    played: list = []
    real_play = pb.tts_mod.play
    pb.tts_mod.play = lambda s, sr, dev, gain=1.0: played.append(dev)   # type: ignore[assignment]
    try:
        q = pb.PlaybackQueue()
        calls: list = []
        q.start()
        q.submit(np.zeros(160, dtype=np.float32), 16000, 3, 1.0, 0.5,
                 on_play=lambda: calls.append("3"))
        for _ in range(60):
            if played:
                break
            time.sleep(0.05)
        check("on_play sa zavolal pri prehratí", calls == ["3"])
        check("prehralo sa na správne zariadenie", played == [3])

        # preplnená fronta: callbacky musia sedieť s vetami, ktoré sa prehrajú
        q.stop()
        q2 = pb.PlaybackQueue()
        done: list = []
        q2.start()
        pb.tts_mod.play = lambda s, sr, dev, gain=1.0: done.append(dev)  # type: ignore[assignment]
        for i in range(9):                            # MAX_QUEUE = 6
            q2.submit(np.zeros(160, dtype=np.float32), 16000, 100 + i, 1.0, 0.5,
                      on_play=lambda i=i: calls.append(f"x{i}"))
        for _ in range(120):
            if len(done) >= 6:
                break
            time.sleep(0.05)
        q2.stop()
        check("po preplnení sa prehralo práve MAX_QUEUE viet", len(done) == 6,
              f"prehrané zariadenia {done}")
        check("prehrali sa najnovšie vety (najstaršia vypadla)",
              done == [103, 104, 105, 106, 107, 108], f"{done}")
    finally:
        pb.tts_mod.play = real_play                  # type: ignore[assignment]


# --- 4) ozvena sa neregistruje pre vetu, ktorú TTS nezvládol
def test_echo_not_registered_on_tts_failure() -> None:
    import core.pipeline as pl
    import core.tts as tts_mod

    class Echo:
        def __init__(self) -> None:
            self.registered: list = []

        def register(self, channel, text, duration=0.0) -> None:
            self.registered.append((channel, text, duration))

        def is_echo(self, channel, text) -> bool:
            return False

    class STT:
        last_backend = "groq"

        def transcribe(self, *a, **kw) -> str:
            return "Dobrý deň."

    class MT:
        def translate(self, text, src, tgt, history="", correction=""):
            return "Good day."

    echo = Echo()
    real_synth = tts_mod.synthesize
    tts_mod.synthesize = lambda *a, **kw: (_ for _ in ()).throw(tts_mod.TTSError("bez siete"))  # type: ignore[assignment]
    try:
        pipe = pl.VoicePipeline(stt=STT(), translator=MT())
        pipe.process(np.full(16000, 0.05, dtype=np.float32), 16000, "sk", "en-US-AriaNeural",
                     None, play_audio=False, echo=echo, channel="K1")
        check("pri zlyhaní TTS sa ozvena neregistruje", echo.registered == [],
              f"registrované {echo.registered}")
    finally:
        tts_mod.synthesize = real_synth              # type: ignore[assignment]


# --- 9) preset z konfigurácie
def test_preset_from_config() -> None:
    from core.settings import LISTEN_PRESETS
    from windows_gui import preset_of
    check("balanced z konfigurácie",
          preset_of({"listen_preset": "balanced"}) is LISTEN_PRESETS["balanced"])
    check("neznámy preset padne na fast",
          preset_of({"listen_preset": "vymysleny"}) is LISTEN_PRESETS["fast"])
    check("chýbajúci kľúč padne na fast", preset_of({}) is LISTEN_PRESETS["fast"])


def main() -> int:
    print("### 1) okno ozveny")
    test_echo_window()
    print("### 2) rozpoznanie zariadenia")
    test_same_device()
    print("### 3) callback prehratia")
    test_playback_callback()
    print("### 4) ozvena pri zlyhaní TTS")
    test_echo_not_registered_on_tts_failure()
    print("### 9) preset z konfigurácie")
    test_preset_from_config()
    print("\nVYSLEDOK:", "OK" if not failures else f"CHYBA ({len(failures)}): {failures}")
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())

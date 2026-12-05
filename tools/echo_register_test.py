"""Ozvena sa smie registrovať len vtedy, keď zvuk naozaj odznel.

Prečo na tom záleží: záznam v EchoGuarde znamená „toto som prehral, keď to
mikrofón zachytí, je to ozvena". Keď sa zvuk neprehral (tichý test, odpojené
zariadenie), záznam je lož — a skutočná replika protistrany s rovnakým
textom sa zahodí.

Testy sú bez zvukovky: `tts.play` aj `tts.synthesize` sú podvrhnuté.

    python tools/echo_register_test.py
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

import numpy as np                                          # noqa: E402

import core.pipeline as pl                                  # noqa: E402
import core.playback as pb                                  # noqa: E402
import core.tts as tts_mod                                  # noqa: E402
from core.echo import EchoGuard                              # noqa: E402

SR = 16000
bad: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  {'ok ' if cond else 'CHYBA'} {name}{(' | ' + detail) if detail else ''}")
    if not cond:
        bad.append(name)


class STT:
    last_backend = "groq"

    def transcribe(self, *a, **kw) -> str:
        return "Dobrý deň, počujete ma?"


class MT:
    def translate(self, text, src, tgt, history="", correction=""):
        return "Hello, can you hear me?"


def make_pipeline() -> pl.VoicePipeline:
    return pl.VoicePipeline(stt=STT(), translator=MT())


def audio() -> np.ndarray:
    return (0.15 * np.sin(2 * np.pi * 220 * np.arange(int(SR * 1.2)) / SR)).astype(np.float32)


def registered(guard: EchoGuard) -> list:
    with guard._lock:                                        # noqa: SLF001
        return list(guard._spoken)


def main() -> int:
    real_synth, real_decode, real_play = tts_mod.synthesize, tts_mod.decode, tts_mod.play
    tts_mod.synthesize = lambda *a, **kw: b"mp3"
    tts_mod.decode = lambda mp3: (np.zeros(int(SR * 1.5), dtype=np.float32), SR)

    try:
        # 1) bez zvuku (selftest, tiché testy) - nič sa neprehralo, nič sa neregistruje
        guard = EchoGuard()
        make_pipeline().process(audio(), SR, "sk", "en-US-AriaNeural", None,
                                play_audio=False, echo=guard, channel="K1")
        check("play_audio=False neregistruje nič", registered(guard) == [], str(registered(guard)))

        # 2) priame prehratie: registruje sa
        played: list = []
        tts_mod.play = lambda s, sr, dev, gain=1.0: played.append(dev)
        guard = EchoGuard()
        make_pipeline().process(audio(), SR, "sk", "en-US-AriaNeural", None,
                                play_audio=True, echo=guard, channel="K1")
        check("úspešné prehratie registruje", len(registered(guard)) == 1, str(registered(guard)))
        check("prehratie prebehlo", played == [None], str(played))

        # 3) zariadenie zlyhalo - registrácia musí zmiznúť
        def boom(*a, **kw):
            raise RuntimeError("zariadenie odpojené")

        tts_mod.play = boom
        guard = EchoGuard()
        try:
            make_pipeline().process(audio(), SR, "sk", "en-US-AriaNeural", None,
                                    play_audio=True, echo=guard, channel="K1")
        except RuntimeError:
            pass          # chybu prehratia rieši GUI (_work_loop ju zaloguje)
        check("zlyhané prehratie nenechá registráciu", registered(guard) == [], str(registered(guard)))

        # 4) cez frontu: registrácia až pri skutočnom prehratí
        tts_mod.play = lambda s, sr, dev, gain=1.0: played.append(dev)
        guard = EchoGuard()
        q = pb.PlaybackQueue()
        q.start()
        item = make_pipeline().process(audio(), SR, "sk", "en-US-AriaNeural", 7,
                                       play_audio=True, echo=guard, channel="K1", playback=q)
        check("po zaradení do fronty ešte nie je registrované", registered(guard) == [],
              str(registered(guard)))
        for _ in range(80):
            if registered(guard):
                break
            time.sleep(0.05)
        check("po prehratí z fronty registrované je", len(registered(guard)) == 1,
              str(registered(guard)))
        q.stop()

        # 5) fronta + zlyhané zariadenie: rollback
        tts_mod.play = boom
        guard = EchoGuard()
        q = pb.PlaybackQueue()
        q.start()
        make_pipeline().process(audio(), SR, "sk", "en-US-AriaNeural", 7,
                                play_audio=True, echo=guard, channel="K1", playback=q)
        for _ in range(60):
            if q.errors:
                break
            time.sleep(0.05)
        time.sleep(0.2)
        check("zlyhanie vo fronte vráti registráciu späť", registered(guard) == [],
              str(registered(guard)))
        q.stop()

        # 6) RepeatGuard počíta len tie, čo prešli
        from core.echo import RepeatGuard
        rep = RepeatGuard(window=15.0, limit=3)
        for i in range(5):
            rep.is_repeat("K1", "Toto je test.")
        check("samotné pýtanie sa nepočíta", rep.is_repeat("K1", "Toto je test.") is False)
        for _ in range(3):
            rep.record("K1", "Iná veta.")
        check("po troch prejdených je štvrtá opakovanie",
              rep.is_repeat("K1", "Iná veta.") is True)

    finally:
        tts_mod.synthesize, tts_mod.decode, tts_mod.play = real_synth, real_decode, real_play

    print("\nVYSLEDOK:", "OK" if not bad else f"CHYBA ({len(bad)}): {bad}")
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())

"""Live Voice Translator - CLI verzia (rovnaké jadro ako GUI).

Drž Space = nahrávaj, pusti = prelož a prehraj. Bez knižnice `keyboard`
použi --seconds N: stlač Enter a nahrá sa pevná dĺžka.

    runtime\\python.exe cli_translator.py --list
    runtime\\python.exe cli_translator.py --sec 4 --src sk --voice en-US-AriaNeural
    runtime\\python.exe cli_translator.py --mic "Headset" --out "Headphones"
"""
from __future__ import annotations

import argparse
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
try:  # konzola Windows je cp1250 a padá na znakoch ako "→"
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

import numpy as np                        # noqa: E402

from core import devices as dev_mod       # noqa: E402
from core.pipeline import VoicePipeline   # noqa: E402
from core.settings import VOICES, load_config, load_env, save_config   # noqa: E402

try:
    import keyboard
except Exception:  # pragma: no cover
    keyboard = None


def print_devices() -> None:
    print("\n--- VSTUPY ---")
    for d in dev_mod.inputs():
        print(f"  {d.index:>3}  {d.label()}")
    print("--- VÝSTUPY ---")
    for d in dev_mod.outputs():
        print(f"  {d.index:>3}  {d.label()}")
    print()


def find_device(kind: str, needle: str):
    pool = dev_mod.inputs() if kind == "input" else dev_mod.outputs()
    needle = (needle or "").lower()
    for d in pool:
        if needle and needle in d.name.lower():
            return d
    return dev_mod.pick(pool, "")


def main() -> int:
    cfg = load_config()
    ap = argparse.ArgumentParser(description="Live Voice Translator (CLI)")
    ap.add_argument("--list", action="store_true", help="vypíš zariadenia a skonči")
    ap.add_argument("--mic", default=cfg.get("input_name", ""), help="časť názvu vstupu")
    ap.add_argument("--out", default=cfg.get("output_name", ""), help="časť názvu výstupu")
    ap.add_argument("--src", default=cfg.get("src_lang", "sk"), choices=list(VOICES))
    ap.add_argument("--voice", default=cfg.get("tgt_voice", "en-US-AriaNeural"))
    ap.add_argument("--bypass", action="store_true", help="len prehrať pôvodný zvuk")
    ap.add_argument("--sec", type=float, default=0.0,
                    help="namiesto PTT nahrávaj pevný počet sekúnd po Enteri")
    ap.add_argument("--once", action="store_true", help="jedno kolo a koniec")
    args = ap.parse_args()

    load_env()
    if args.list:
        print_devices()
        return 0

    mic = find_device("input", args.mic)
    out = find_device("output", args.out)
    if mic is None or out is None:
        print("Nenašiel som zariadenia. Spusti s --list.")
        return 2
    print(f"vstup : {mic.label()}\nvýstup: {out.label()}\nhlas  : {args.voice} ({args.src} → {args.voice[:2]})")

    cfg.update({"input_name": mic.name, "input_hostapi": mic.hostapi,
                "output_name": out.name, "output_hostapi": out.hostapi,
                "src_lang": args.src, "tgt_voice": args.voice,
                "bypass": bool(args.bypass)})
    save_config(cfg)

    pipeline = VoicePipeline()
    samplerate = 16000
    for sr in (16000, mic.default_sr):
        try:
            import sounddevice as sd
            sd.check_input_settings(device=mic.index, samplerate=sr, channels=1, dtype="float32")
            samplerate = sr
            break
        except Exception:
            continue

    def emit(stage: str, text: str) -> None:
        print(f"  [{stage}] {text}")

    def run(audio: np.ndarray, sr: int) -> None:
        res = pipeline.process(audio, sr, args.src, args.voice, out.index,
                               bypass=args.bypass, emit=emit)
        if res.warnings and not res.translation:
            print(f"  ! {'; '.join(res.warnings)}")
        print(f"  → STT {res.t_stt:.2f}s · MT {res.t_mt:.2f}s · TTS {res.t_tts:.2f}s\n")

    # ---- režim s pevnou dĺžkou (bez globálnej skratky)
    if args.sec > 0:
        import sounddevice as sd
        print(f"Enter = nahrať {args.sec:.0f} s (Ctrl+C koniec)")
        while True:
            try:
                input()
            except (EOFError, KeyboardInterrupt):
                return 0
            frames: list[np.ndarray] = []
            try:
                with sd.InputStream(device=mic.index, channels=1, samplerate=samplerate,
                                    dtype="float32",
                                    callback=lambda i, f, t, s: frames.append(i.copy())):
                    time.sleep(args.sec)
            except Exception as exc:
                print("  mikrofón zlyhal:", exc)
                continue
            audio = np.concatenate(frames).reshape(-1) if frames else np.zeros(0, np.float32)
            print(f"  nahraté {len(audio) / samplerate:.2f} s")
            run(audio, samplerate)
            if args.once:
                return 0

    # ---- PTT režim
    if keyboard is None:
        print("Chýba knižnica 'keyboard' – použi --sec N.")
        return 2

    import sounddevice as sd
    state = {"rec": False}
    frames: list[np.ndarray] = []
    lock = threading.Lock()
    stop_all = threading.Event()

    def callback(indata, n, t, status):
        if state["rec"]:
            with lock:
                frames.append(indata.copy())

    stream = sd.InputStream(device=mic.index, channels=1, samplerate=samplerate,
                            dtype="float32", callback=callback)
    stream.start()
    print("Drž SPACE a hovor; pusti Space = preklad. ESC = koniec.\n")

    def on_press(_e):
        if state["rec"]:
            return
        with lock:
            frames.clear()
        state["rec"] = True
        print("● nahrávam…", end="", flush=True)

    def on_release(_e):
        if not state["rec"]:
            return
        state["rec"] = False
        with lock:
            captured = list(frames)
            frames.clear()
        if state.get("busy"):
            print("\r(predošlá veta sa ešte spracúva - nová sa zahodila)   ")
            return
        audio = np.concatenate(captured).reshape(-1) if captured else np.zeros(0, np.float32)
        # STT + preklad + TTS trvajú sekundy; v hook vlákne by zablokovali
        # klávesnicu a druhé stlačenie Space by sa stratilo
        state["busy"] = True

        def work() -> None:
            try:
                print("\r⏳ spracúvam…                      ")
                run(audio, samplerate)
            finally:
                state["busy"] = False

        threading.Thread(target=work, daemon=True).start()

    keyboard.on_press_key("space", on_press, suppress=False)
    keyboard.on_release_key("space", on_release)
    try:
        while not stop_all.is_set():
            if keyboard.is_pressed("esc"):
                break
            time.sleep(0.05)
    except KeyboardInterrupt:
        pass
    finally:
        keyboard.unhook_all()
        stream.stop()
        stream.close()
    print("koniec.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

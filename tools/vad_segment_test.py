"""Test delenia reči (VAD): koľko sa stratí a či sa veta nerozsekne.

Dialógový test VAD obchádza (posiela hotové výpovede). Tu ide reč cez
segmentátor po 50 ms blokoch, ako v appke, a meria sa:

* na koľko výpovedí sa veta rozdelí (1 je správne),
* koľko percent audia sa stratí na hraniciach (cieľ > 95 %),
* či sa začiatok slova nezachytí (pre-roll).

    .venv\\Scripts\\python.exe -E -s tools/vad_segment_test.py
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

import numpy as np                                    # noqa: E402

from core import tts as TTS                           # noqa: E402
from core.listen import Listener                      # noqa: E402
from core.settings import LISTEN_PRESETS              # noqa: E402

SR = 16000
VOICE = "sk-SK-LukasNeural"
BLOCK = 0.05

CASES = [
    ("krátka veta", "Ahoj, počuješ ma dobre?"),
    ("stredná veta", "Potrebujeme presunúť stretnutie na piatok popoludní."),
    ("dve vety v jednej výpovedi",
     "Dobrý deň, potrebujeme presunúť stretnutie na piatok. Ráno máme kontrolu na stavbe."),
    ("dlhá súvislá veta",
     "Povedal som mu, že ak nebude mať potvrdenie do štvrtka, budeme musieť celú dodávku "
     "presunúť na ďalší mesiac a to už zákazník neprijme."),
]


def synth(text: str) -> np.ndarray:
    mp3 = TTS.synthesize(text, VOICE)
    audio, sr = TTS.decode(mp3)
    if sr != SR:                                       # VAD beží na 16 kHz
        from core.dsp import resample_fft
        audio = resample_fft(audio, sr, SR)
    return np.asarray(audio, dtype=np.float32).reshape(-1)


def speech_bounds(audio: np.ndarray) -> tuple[float, float]:
    """Kde v nahratí naozaj začína a končí reč (podľa energie, nie podľa dĺžky).

    Porovnávať dĺžku výpovede s celým súborom je zavádzajúce: TTS má na začiatku
    aj na konci ticho, ktoré VAD správne odreže.
    """
    frame = int(SR * 0.02)
    if len(audio) < frame:
        return 0.0, len(audio) / SR
    energy = np.array([float(np.sqrt(np.mean(audio[i:i + frame] ** 2)))
                       for i in range(0, len(audio) - frame, frame)])
    if energy.size == 0:
        return 0.0, len(audio) / SR
    floor = float(np.percentile(energy, 10))
    thr = max(floor * 3.0, 0.004)
    loud = np.where(energy >= thr)[0]
    if loud.size == 0:
        return 0.0, len(audio) / SR
    return loud[0] * 0.02, (loud[-1] + 1) * 0.02


def run_vad(audio: np.ndarray, preset: str) -> list[float]:
    """Prejde audio po blokoch a vráti dĺžky výpovedí v sekundách."""
    listener = Listener(device=None, samplerate=SR, **LISTEN_PRESETS[preset])
    durations: list[float] = []

    def on_utt(utt) -> None:
        durations.append(utt.duration)

    n = int(SR * BLOCK)
    for start in range(0, len(audio), n):
        listener._feed(audio[start:start + n], on_utt, None)   # noqa: SLF001
    # dozvuk: dotlač ticho, aby sa posledná výpoveď uzavrela
    silence = np.zeros(int(SR * (LISTEN_PRESETS[preset]["silence_end"] + 0.2)), dtype=np.float32)
    for start in range(0, len(silence), n):
        listener._feed(silence[start:start + n], on_utt, None)  # noqa: SLF001
    return durations


def main() -> int:
    ok = True
    def check_fragments(text: str, preset: str) -> None:
        """Dlhú vetu rozdeľ na výpovede, prepíš každú a porovnaj spojenie."""
        from core.stt import STTEngine
        from core.filters import normalise
        from difflib import SequenceMatcher
        audio = synth(text)
        durations = run_vad(audio, preset)
        if len(durations) < 2:
            print(f"  (preset {preset}: veta sa nedelila - {len(durations)} výpoveď)")
            return
        stt = STTEngine(provider="groq", max_per_minute=120)
        listener = Listener(device=None, samplerate=SR, **LISTEN_PRESETS[preset])
        parts: list = []

        def on_utt(utt) -> None:
            parts.append(utt.audio)

        n = int(SR * BLOCK)
        for start in range(0, len(audio), n):
            listener._feed(audio[start:start + n], on_utt, None)   # noqa: SLF001
        silence = np.zeros(int(SR * 0.8), dtype=np.float32)
        for start in range(0, len(silence), n):
            listener._feed(silence[start:start + n], on_utt, None)  # noqa: SLF001
        texts = [stt.transcribe(p, SR, language="sk") for p in parts]
        joined = " ".join(texts)
        ratio = SequenceMatcher(None, normalise(text), normalise(joined)).ratio()
        print(f"  fragmenty ({preset}): {len(texts)}")
        for t in texts:
            print(f"     „{t}\"")
        print(f"     spojenie vs originál: {ratio:.0%}")
        return ratio

    for preset in ("fast", "balanced"):
        print(f"\n### preset {preset} (ticho = koniec vety "
              f"{LISTEN_PRESETS[preset]['silence_end']} s)")
        for name, text in CASES:
            audio = synth(text)
            onset, offset = speech_bounds(audio)
            speech = max(0.01, offset - onset)
            durations = run_vad(audio, preset)
            covered = sum(durations)
            ratio = covered / speech
            # výpovede majú obsahovať celú reč a len rozumný okraj okolo
            good = 0.95 <= ratio <= 1.6 and len(durations) >= 1
            ok = ok and good
            print(f"  {'ok ' if good else 'CHYBA'} {name}: reč {speech:.2f} s -> "
                  f"{len(durations)} výpovedí {[round(d,2) for d in durations]} "
                  f"(pokrytie reči {ratio:.0%})")
    print("\n### kontrola fragmentov (či rez nepresekol slovo)")
    check_fragments(CASES[3][1], "fast")

    print("\nVYSLEDOK:", "OK" if ok else "CHYBA")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

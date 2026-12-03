"""Malé DSP pomôcky, ktoré potrebuje STT aj prehrávanie."""
from __future__ import annotations

import numpy as np


def peak(x: np.ndarray) -> float:
    if x is None or len(x) == 0:
        return 0.0
    return float(np.max(np.abs(np.asarray(x, dtype=np.float32))))


def resample_fft(x: np.ndarray, sr_in: int, sr_out: int) -> np.ndarray:
    """Prevzorkovanie cez spektrum - bez aliasov, pre pár sekúnd audia dosť rýchle.

    WASAPI v zdieľanom režime neprevzorkováva, takže bez tohto kroku sa
    24 kHz MP3 z Edge TTS na 48 kHz zariadení vôbec neotvorí.
    """
    x = np.asarray(x, dtype=np.float32).reshape(-1)
    if sr_in == sr_out or x.size == 0:
        return x
    n_in = x.size
    n_out = int(round(n_in * sr_out / sr_in))
    if n_out < 2:
        return np.zeros(0, dtype=np.float32)
    spec = np.fft.rfft(x)
    m = n_out // 2 + 1
    if m <= spec.size:
        spec_out = spec[:m]
    else:
        spec_out = np.zeros(m, dtype=np.complex128)
        spec_out[: spec.size] = spec
    y = np.fft.irfft(spec_out, n=n_out)
    return (y * (n_out / n_in)).astype(np.float32)


class StreamingResampler:
    """Priebežné prevzorkovanie po blokoch bez skokov na hraniciach.

    FFT prevzorkovanie berie každý blok ako samostatnú periódu, takže na
    spojoch blokov vzniká zlom (= klikanie). Tu sa interpoluje lineárne
    s fázou prenášanou medzi blokmi: spojitý výsledok, ~0,03 % chyby dĺžky.
    Na púhy presun zvuku (bypass) je to správna voľba; na STT sa používa
    `resample_fft` na celej výpovedi, kde je kvalita dôležitejšia.
    """

    def __init__(self, sr_in: int, sr_out: int) -> None:
        self.sr_in = int(sr_in)
        self.sr_out = int(sr_out)
        self.step = self.sr_in / float(self.sr_out) if self.sr_out else 1.0
        self.phase = 0.0
        self.prev = 0.0

    def process(self, block: np.ndarray) -> np.ndarray:
        block = np.asarray(block, dtype=np.float32).reshape(-1)
        if self.sr_in == self.sr_out:
            return block
        if block.size == 0:
            return block

        # x[0] = posledná vzorka minulého bloku, x[1:] = nový blok
        x = np.concatenate([np.array([self.prev], dtype=np.float32), block])
        last = x.size - 1
        count = int(np.floor((last - self.phase) / self.step)) + 1
        if count <= 0:
            self.phase -= last
            self.prev = float(block[-1])
            return np.zeros(0, dtype=np.float32)

        positions = self.phase + self.step * np.arange(count)
        positions = positions[positions <= last]
        out = np.interp(positions, np.arange(x.size, dtype=np.float64), x).astype(np.float32)

        # posun fázy podľa toho, koľko vzoriek sa naozaj vyrobilo (positions
        # sa filtrujú, takže count a len(positions) sa môžu líšiť o 1)
        self.phase = self.phase + len(positions) * self.step - last
        self.prev = float(block[-1])
        return out

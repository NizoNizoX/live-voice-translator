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

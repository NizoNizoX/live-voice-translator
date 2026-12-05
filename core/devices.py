"""Výber audio zariadení cez sounddevice.

Indexy zariadení sa medzi spusteniami menia (Bluetooth sa pripája/odpája),
preto sa v konfigurácii ukladá dvojica (názov, host API) a index sa pri
štarte hľadá znova. To je hlavný dôvod, prečo uložené číslo nestačí.
"""
from __future__ import annotations

from dataclasses import dataclass

import sounddevice as sd


@dataclass
class Device:
    index: int
    name: str
    hostapi: str
    max_in: int
    max_out: int
    default_sr: int

    @property
    def is_input(self) -> bool:
        return self.max_in > 0

    @property
    def is_output(self) -> bool:
        return self.max_out > 0

    def label(self) -> str:
        return f"{self.name}  [{self.hostapi}]"


#: poradie host API pri zhode názvu zariadenia.
#: Vstup: na tomto stroji sníma Bluetooth headset LEN cez WASAPI - MME aj
#: DirectSound vracajú presné nuly (overené meraním úrovní počas reči).
#: Výstup: WASAPI má najnižšiu latenciu; ak neprijme frekvenciu, náš kód
#: prevzorkuje, takže je bezpečný aj tam.
HOST_PREF = {
    "input": ("Windows WASAPI", "Windows DirectSound", "MME"),
    "output": ("Windows WASAPI", "Windows DirectSound", "MME"),
}

#: Host API, ktoré sounddevice v blocking režime nevie otvoriť. WDM-KS vráti
#: „Blocking API not supported yet" pri každom zariadení (overené na všetkých
#: 6 WDM-KS výstupoch tohto stroja) - v zozname by len mástli a náhrada
#: vybraná podľa názvu na nich spadla.
UNUSABLE_HOSTAPIS = {"Windows WDM-KS"}


def _hostapi_name(index: int) -> str:
    try:
        return sd.query_hostapis(index)["name"]
    except Exception:
        return "?"


def list_devices() -> list[Device]:
    out: list[Device] = []
    try:
        raw = sd.query_devices()
    except Exception:
        return out
    for idx, dev in enumerate(raw):
        max_in = int(dev.get("max_input_channels") or 0)
        max_out = int(dev.get("max_output_channels") or 0)
        if not max_in and not max_out:
            continue
        api = _hostapi_name(int(dev.get("hostapi") or 0))
        if api in UNUSABLE_HOSTAPIS:
            continue
        out.append(
            Device(
                index=idx,
                name=str(dev.get("name") or f"device {idx}"),
                hostapi=api,
                max_in=max_in,
                max_out=max_out,
                default_sr=int(dev.get("default_samplerate") or 44100),
            )
        )
    return out


def inputs() -> list[Device]:
    return [d for d in list_devices() if d.is_input]


def outputs() -> list[Device]:
    return [d for d in list_devices() if d.is_output]


def find(devices: list[Device], name: str, hostapi: str = "") -> Device | None:
    """Nájde zariadenie podľa uloženého názvu; host API rozhoduje pri zhode mien."""
    if not name:
        return None
    same_name = [d for d in devices if d.name == name]
    if not same_name:
        return None
    if hostapi:
        for d in same_name:
            if d.hostapi == hostapi:
                return d
    kind = "input" if same_name[0].is_input else "output"
    for wanted in HOST_PREF[kind]:
        for d in same_name:
            if d.hostapi == wanted:
                return d
    return same_name[0]


def alternatives(devices: list[Device], name: str, hostapi: str = "") -> list[Device]:
    """Rovnaké zariadenie cez iné host API - sem siahnuť, keď jedno dáva ticho."""
    return [d for d in devices if d.name == name and d.hostapi != hostapi]


def pick(devices: list[Device], name: str, hostapi: str = "") -> Device | None:
    """Uložené zariadenie, inak systémový default príslušného smeru."""
    found = find(devices, name, hostapi)
    if found:
        return found
    if not devices:
        return None
    try:
        # devices[0] môže byť duplexné zariadenie (má vstup aj výstup), takže
        # jeho is_input nehovorí o smere zoznamu - rozhoduje väčšina
        inputs = sum(1 for d in devices if d.is_input)
        kind = "input" if inputs > len(devices) / 2 else "output"
        default_idx = sd.default.device[0 if kind == "input" else 1]
    except Exception:
        default_idx = -1
    for d in devices:
        if d.index == default_idx:
            return d
    return devices[0]

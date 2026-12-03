"""Základné nastavenia a klúče pre Live Voice Translator.

Kľúče sa berú z prostredia; ak chýbajú, načítajú sa z .env v koreni projektu
(súbor nie je v gite). Nič sa nevypisuje - ani do logu.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = PROJECT_ROOT / ".env"
CONFIG_JSON = PROJECT_ROOT / "translator_config.json"

#: jazyk -> názov pre prompt a pre Whisper
LANGS = {
    "sk": "Slovak",
    "en": "English",
    "de": "German",
    "cs": "Czech",
}

#: hlasy Edge TTS zoradené po jazykoch; prvý v každom jazyku je default
VOICES = {
    "sk": [
        ("sk-SK-LukasNeural", "Lukáš (mužský)"),
        ("sk-SK-ViktoriaNeural", "Viktória (ženský)"),
    ],
    "en": [
        ("en-US-AriaNeural", "Aria (ženský, US)"),
        ("en-US-AndrewNeural", "Andrew (mužský, US)"),
        ("en-GB-SoniaNeural", "Sonia (ženský, UK)"),
        ("en-GB-RyanNeural", "Ryan (mužský, UK)"),
    ],
    "de": [
        ("de-DE-KatjaNeural", "Katja (ženský)"),
        ("de-DE-ConradNeural", "Conrad (mužský)"),
    ],
    "cs": [
        ("cs-CZ-VlastaNeural", "Vlasta (ženský)"),
        ("cs-CZ-AntoninNeural", "Antonín (mužský)"),
    ],
}

DEFAULT_CONFIG = {
    "input_name": "",
    "input_hostapi": "",
    "output_name": "",
    "output_hostapi": "",
    "src_lang": "sk",
    "tgt_voice": "en-US-AriaNeural",
    "bypass": False,
    "global_hotkey": False,
    "sample_rate": 16000,
    #: režim počúvania protistrany (hovor -> ty)
    "mode": "ptt",                  # "ptt" alebo "listen"
    "listen_input_name": "",
    "listen_input_hostapi": "",
    "listen_lang": "en",
    "listen_voice": "sk-SK-LukasNeural",
    "listen_preset": "fast",         # fast | balanced | calm
    "talk_mic_name": "",
    "talk_mic_hostapi": "",
    "talk_out_name": "",
    "talk_out_hostapi": "",
    "talk_voice": "en-US-AndrewNeural",
    "stt_provider": "auto",
    "translator_backend": "deepseek",           # deepseek (0,57 s) | gemini (2,0 s)
    "translator_model": "gemini-4-hydrogen",
    "glossary": {},                             # {"Kovostroj": "Kovostroj", "zmluva": "contract"}
    "stt_max_per_minute": 120,  # platený Developer tier (400/min); free tier 20/min
    "stt_filter_hallucinations": True,
    # kanál 1 (typicky mikrofón -> kábel) a kanál 2 (loopback -> slúchadlá);
    # hodnoty: názov zariadenia (loopback) alebo [názov, hostAPI]
    "ch1_in": None, "ch1_lang": "sk", "ch1_out": None, "ch1_voice": "en-US-AriaNeural",
    "ch2_in": None, "ch2_lang": "en", "ch2_out": None, "ch2_voice": "sk-SK-LukasNeural",
}

#: ako rýchlo sa reč delí na vety. Kratšie kusy = skorší preklad, ale viac
#: volaní API a občas odseknutá veta; dlhšie kusy = plynulejší preklad, ale
#: človek čaká, kým druhý domluví.
LISTEN_PRESETS = {
    "fast": {"min_speech": 0.30, "silence_end": 0.35, "max_len": 5.0, "rel": 2.6,
             "floor_rms": 0.006, "rel_rms": 2.8},
    "balanced": {"min_speech": 0.35, "silence_end": 0.45, "max_len": 8.0, "rel": 2.8,
                 "floor_rms": 0.005, "rel_rms": 2.5},
    "calm": {"min_speech": 0.40, "silence_end": 0.60, "max_len": 12.0, "rel": 3.0,
             "floor_rms": 0.005, "rel_rms": 2.5},
}


def load_env() -> None:
    """Načíta .env do os.environ; existujúce premenné neprepisuje."""
    if not ENV_PATH.exists():
        return
    for raw in ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def api_key(name: str) -> str:
    load_env()
    return os.environ.get(name, "").strip()


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_JSON.exists():
        try:
            data = json.loads(CONFIG_JSON.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                cfg.update({k: v for k, v in data.items() if v is not None})
        except (OSError, ValueError):
            pass
    return cfg


def save_config(cfg: dict) -> None:
    try:
        CONFIG_JSON.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def voice_lang(voice: str) -> str:
    """Jazyk cieľového hlasu z jeho názvu (sk-SK-LukasNeural -> sk)."""
    return voice.split("-", 1)[0].lower() if "-" in voice else "en"

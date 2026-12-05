"""Porovnávanie názvov audio zariadení bez závislostí (čistý stdlib).

Windows dáva tomu istému fyzickému zariadeniu rôzne mená podľa host API
a podľa toho, ktorý koncový bod (endpoint) sa používa:

    „Speakers (Realtek(R) Audio)"
    „Speakers (Realtek High Definition Audio)"

Naopak, dve rôzne zariadenia toho istého výrobcu vyzerajú takmer rovnako:

    „Speakers (Logitech Z200)"  vs  „Speakers (Logitech Z623)"

Toto je jediné miesto, kde sa to rozhoduje. Používa ho GUI (stíšenie
mikrofónu, keď je vstup a výstup to isté zariadenie) aj testy — a testy
nesmú potrebovať PyQt6 ani sounddevice, preto je modul bez závislostí.

Pravidlá:
1. Meno sa rozdelí na **typ** („Speakers", „Microphone", „Headphones")
   a **model** (časť v zátvorke).
2. Model sa porovná po slovách bez výplňových slov („audio", „usb", „device").
   Jednociferné **čísla** sa nevyhadzujú — rozlišujú porty („2- USB", „3- USB").
3. Typ rozhoduje o kompatibilite: reproduktor a mikrofón toho istého codecu
   nie sú to isté zariadenie, ale slúchadlá a ich mikrofón áno (jeden BT kus).
"""
from __future__ import annotations

import re
import unicodedata

#: slová, ktoré nerozlišujú zariadenie (vata v názvoch Windows)
FILLER = {
    "audio", "device", "devices", "high", "definition", "definitionaudio",
    "usb", "default", "wasapi", "wdm", "ks", "directsound", "mme",
    "output", "input", "vystup", "vstup", "zarizeni", "zariadenie",
}

#: typy koncových bodov
OUT = "out"          # reproduktory
IN = "in"            # mikrofón
HEADSET = "headset"  # slúchadlá / headset (majú aj mikrofón)
UNKNOWN = "?"

TYPE_WORDS = {
    "speakers": OUT, "speaker": OUT, "reproduktory": OUT, "reproduktor": OUT,
    "line out": OUT, "digital output": OUT,
    "microphone": IN, "mic": IN, "mikrofon": IN, "line in": IN, "stereo mix": IN,
    "headphones": HEADSET, "headphone": HEADSET, "headset": HEADSET,
    "sluchadla": HEADSET, "sluchadlo": HEADSET, "earbuds": HEADSET,
    "hands free": HEADSET, "handsfree": HEADSET,
}

#: dvojice typov, ktoré môžu byť to isté fyzické zariadenie
COMPATIBLE = {(OUT, OUT), (IN, IN), (HEADSET, HEADSET), (HEADSET, IN), (IN, HEADSET)}

#: koncovky, ktoré nehovoria nič o identite zariadenia
#: koncovky v zátvorkách aj hranatých zátvorkách (GUI píše „[Loopback]")
SUFFIX_RE = re.compile(
    r"[\[(]\s*(?:wasapi|loopback|wdm-ks|directsound|mme)\s*[\])]", re.I)
PAREN_RE = re.compile(r"^([^(]*?)\s*\((.*)\)\s*$")


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return text.lower().strip()


def _clean_name(name: str) -> str:
    return " ".join(SUFFIX_RE.sub(" ", name or "").split())


def split_name(name: str) -> tuple[str, str]:
    """Vráti (typ, model). „Speakers (Realtek Audio)" -> ("out", "realtek audio")."""
    clean = _clean_name(name)
    folded = _fold(clean)
    if folded in TYPE_WORDS:
        return TYPE_WORDS[folded], ""
    match = PAREN_RE.match(clean)
    if match:
        kind_text, model = match.group(1).strip(), match.group(2).strip()
        # „Headset Earphone (Jabra)" - typ môže byť aj viacslovný
        kind = TYPE_WORDS.get(_fold(kind_text))
        if kind is None:
            for word, mapped in TYPE_WORDS.items():
                if word in _fold(kind_text):
                    kind = mapped
                    break
        return kind or UNKNOWN, model
    # bez zátvorky: typ je prvé slovo, ak ho poznáme
    first = _fold(clean).split(" ", 1)
    kind = TYPE_WORDS.get(first[0]) if first else None
    if kind:
        rest = clean.split(" ", 1)[1] if " " in clean else ""
        return kind, rest
    return UNKNOWN, clean


def _tokens(model: str) -> set[str]:
    tokens = {t for t in re.split(r"[^0-9a-z]+", _fold(model)) if t}
    # jednopísmenové slová sú šum („Realtek(R)" -> "r"), ale číslice NIE:
    # práve „2" vs „3" rozlišuje dva rôzne USB prevodníky
    return {t for t in tokens if t not in FILLER and (len(t) > 1 or t.isdigit())}


def same_device(a: str, b: str) -> bool:
    """True = oba názvy označujú to isté fyzické zariadenie.

    Použitie: keď je vstup a výstup „to isté", mikrofón sa počas prehrávania
    stíši. Falošné True znamená zbytočné stíšenie, falošné False znamená
    slučku (kanál prekladá sám seba) — preto sa porovnáva konzervatívne.
    """
    if not (a or "").strip() or not (b or "").strip():
        return False
    fa, fb = _fold(_clean_name(a)), _fold(_clean_name(b))
    if fa == fb:
        return True

    kind_a, model_a = split_name(a)
    kind_b, model_b = split_name(b)
    if (kind_a, kind_b) not in COMPATIBLE:
        return False

    tokens_a, tokens_b = _tokens(model_a), _tokens(model_b)
    if not tokens_a or not tokens_b:
        # model sa nedá porovnať (napr. „Speakers (Audio)") - zostaň pri type
        return _tokens(_clean_name(a)) == _tokens(_clean_name(b)) and bool(_tokens(_clean_name(a)))
    return tokens_a == tokens_b

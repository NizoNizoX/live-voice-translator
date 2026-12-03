"""Filtre na výstup Whisperu.

Whisper na tichu, šume alebo hudbe rád „vymyslí" zdvorilostné frázy —
najčastejšie „Thank you for your attention", „Ďakujem", „Subtitles by…".
V hovore sa to prejaví ako nekonečné „Ďakujem → Thank you → Ďakujem".
Preto sa krátke a známe halucinácie zahadzujú ešte pred prekladom.
"""
from __future__ import annotations

import re
import unicodedata

#: frázy, ktoré Whisper vyrába na ticho/šum (normalizované: bez diakritiky, malé)
HALLUCINATIONS = {
    "thank you", "thanks", "thank you very much", "thank you for watching",
    "thank you for your attention", "thanks for watching", "please subscribe",
    "subscribe to my channel", "subtitles by", "subs by", "amara org",
    "you", "bye", "bye bye", "okay", "ok", "so", "yeah", "hmm", "mm",
    "dakujem", "dakujem za pozornost", "dakujem za pozornosť", "dakujem pekne",
    "děkuji", "dekuji", "titulky", "titulky vytvoril", "preklad",
    "prosim", "prosím", "ahoj", "dobry den",
    "you mark", "it s", "the end", "so", "and",
}

_PUNCT = re.compile(r"[^\w\s]", re.UNICODE)
_SPACES = re.compile(r"\s+")


def normalise(text: str) -> str:
    """Malé písmená, bez diakritiky a interpunkcie."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = _PUNCT.sub(" ", text.lower())
    return _SPACES.sub(" ", text).strip()


def is_hallucination(text: str) -> bool:
    t = normalise(text)
    if not t:
        return True
    # jednopísmenkové úlomky ("S.", "It's" -> "it s") nesú nulovú informáciu
    words = [w for w in t.split() if len(w) > 1]
    t = " ".join(words)
    letters = sum(1 for ch in t if ch.isalpha())
    if letters < 3:
        return True
    if t in HALLUCINATIONS:
        return True
    # tá istá fráza trikrát za sebou: "thank you thank you thank you"
    if len(words) >= 6 and len(set(words)) <= 2:
        return True
    return False

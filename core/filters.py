"""Filtre na výstup Whisperu.

Whisper na tichu, šume alebo hudbe rád „vymyslí" zdvorilostné frázy —
najčastejšie „Thank you for your attention", „Ďakujem", „Subtitles by…".
V hovore sa to prejaví ako nekonečné „Ďakujem → Thank you → Ďakujem".

Rozhoduje sa podľa **energie konkrétnej výpovede**:
- ticho/šum + známa fráza  -> halucinácia, zahodiť
- hlasná výpoveď            -> reč, nechať prejsť (aj keď je to „ďakujem")
- úlomky do 3 písmen        -> zahodiť vždy, nemá čo prekladať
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
    "dakujem", "dakujem za pozornost", "dakujem pekne", "dakujem vam",
    "dekuji", "titulky", "titulky vytvoril", "preklad", "prelozil",
    "prosim", "ahoj", "dobry den", "you mark", "it s", "the end", "and",
}

#: nad týmito hodnotami ide o skutočnú reč (na tomto stroji: reč peak ~0,2-0,3,
#: ticho a šum pod 0,01)
SPEECH_PEAK = 0.05
SPEECH_RMS = 0.008

_PUNCT = re.compile(r"[^\w\s]", re.UNICODE)
_SPACES = re.compile(r"\s+")


def normalise(text: str) -> str:
    """Malé písmená, bez diakritiky a interpunkcie."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = _PUNCT.sub(" ", text.lower())
    return _SPACES.sub(" ", text).strip()


def _content(text: str) -> str:
    """Bez jednopísmenkových úlomkov ("It's" -> "it")."""
    return " ".join(w for w in normalise(text).split() if len(w) > 1)


#: krátke odpovede, ktoré v hovore nesú význam ("No.", "Ok.", "Ja.")
SHORT_WORDS = {"no", "nie", "ok", "go", "stop", "ja", "ty", "my", "hej", "jo",
               "yes", "yeah", "nope", "wait", "now", "why", "ano"}


def is_tiny(text: str) -> bool:
    """Úlomky bez informácie ("S.", "It's") - zahadzujú sa vždy.

    Krátke slová ako "No." alebo "Ok." sú v hovore normálna odpoveď, preto
    majú výnimku; bez nej sa jednoslovné odpovede protistrany stratili.
    """
    norm = normalise(text)
    if norm in SHORT_WORDS:
        return False
    letters = sum(1 for ch in _content(text) if ch.isalpha())
    return letters < 3


def is_hallucination(text: str, peak: float | None = None,
                     rms: float | None = None) -> bool:
    """True = zahodiť výpoveď.

    Ak je známa fráza, ale výpoveď mala energiu reči, berie sa ako skutočná
    reč — inak by sa stratilo aj naozaj povedané „ďakujem".
    """
    if is_tiny(text):
        return True

    content = _content(text)
    if not content:
        return True

    quiet = True
    if peak is not None or rms is not None:
        loud = ((peak is not None and peak >= SPEECH_PEAK)
                or (rms is not None and rms >= SPEECH_RMS))
        quiet = not loud
        if loud and content not in HALLUCINATIONS:
            return False           # hlasná a nezvyčajná veta = reč

    if content in HALLUCINATIONS:
        # Pri známych frázach nestačí vysoký PEAK: jeden klik alebo prasknutie
        # dá peak 0,08 s rms 0,002 a Whisper na ňom vyrobí "Ďakujem za
        # pozornosť." Skutočná reč má energiu súvislú, teda aj RMS.
        if peak is not None and rms is not None:
            return not (peak >= SPEECH_PEAK and rms >= SPEECH_RMS)
        return quiet

    words = content.split()
    if len(words) >= 6 and len(set(words)) <= 2:
        return True                # "thank you thank you thank you ..."
    return False

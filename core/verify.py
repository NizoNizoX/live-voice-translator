"""Kontrola správnosti prekladu: čo sa nesmie stratiť ani obrátiť.

Preklad môže byť štylisticky pekný a pritom nesprávny. Tu sa kontrolujú veci,
ktoré majú v hovore následky:

* čísla (cena, čas, množstvo) — musia prejsť v oboch smeroch,
* dni a mesiace — „Friday" sa nesmie vyparávať ani meniť na „5 a.m.",
* negácia — „nemôžeme" sa nesmie stať „we can".

Dni a mesiace sa porovnávajú cez **tvary** (piatok / piatku, marec / marca /
marci), pretože skloňovanie inak robí falošné poplachy. Krátke korene sa zámerne
nepoužívajú: „str" by chytilo aj „stretneme".
"""
from __future__ import annotations

import re
import unicodedata

NUM_RE = re.compile(r"\d+(?:[.,]\d+)?")

#: tvary, ktoré sa v hovore reálne vyskytujú (nominatív + najčastejšie pády)
WEEKDAYS: dict[str, tuple[tuple[str, ...], ...]] = {
    "sk": (("pondelok", "pondelka", "pondelku"),
           ("utorok", "utorka", "utorku"),
           ("stredu", "streda", "strede"),
           ("štvrtok", "štvrtka", "štvrtku"),
           ("piatok", "piatka", "piatku"),
           ("sobotu", "sobota", "sobote"),
           ("nedeľu", "nedeľa", "nedeli")),
    "en": (("monday",), ("tuesday",), ("wednesday",), ("thursday",),
           ("friday",), ("saturday",), ("sunday",)),
    "de": (("montag", "montags"), ("dienstag", "dienstags"), ("mittwoch", "mittwochs"),
           ("donnerstag", "donnerstags"), ("freitag", "freitags"),
           ("samstag", "samstags"), ("sonntag", "sonntags")),
    "cs": (("pondělí", "pondělek"), ("úterý", "úterek"), ("středu", "středa"),
           ("čtvrtek", "čtvrtka"), ("pátek", "pátku"), ("sobotu", "sobota"),
           ("neděli", "neděle")),
}

MONTHS: dict[str, tuple[tuple[str, ...], ...]] = {
    "sk": (("január", "januára", "januári"), ("február", "februára", "februári"),
           ("marec", "marca", "marci"), ("apríl", "apríla", "apríli"),
           ("máj", "mája", "máji"), ("jún", "júna", "júni"),
           ("júl", "júla", "júli"), ("august", "augusta", "auguste"),
           ("september", "septembra", "septembri"), ("október", "októbra", "októbri"),
           ("november", "novembra", "novembri"), ("december", "decembra", "decembri")),
    "en": (("january",), ("february",), ("march",), ("april",), ("may",), ("june",),
           ("july",), ("august",), ("september",), ("october",), ("november",), ("december",)),
    "de": (("januar", "januars"), ("februar", "februars"), ("märz",),
           ("april", "aprils"), ("mai", "mais"), ("juni", "junis"), ("juli", "julis"),
           ("august", "augusts"), ("september", "septembers"), ("oktober", "oktobers"),
           ("november", "novembers"), ("dezember", "dezembers")),
    "cs": (("leden", "ledna"), ("únor", "února"), ("březen", "března"),
           ("duben", "dubna"), ("květen", "května"), ("červen", "června"),
           ("červenec", "července"), ("srpen", "srpna"), ("září",),
           ("říjen", "října"), ("listopad", "listopadu"), ("prosinec", "prosince")),
}

NEGATION = {
    "sk": re.compile(r"\b(nie|nie je|nie sú|nemôž\w*|nebud\w*|nemá\w*|nikdy|žiadn\w*|bez)\b", re.I),
    "cs": re.compile(r"\b(ne|není|nemůž\w*|nebud\w*|nikdy|žádn\w*|bez)\b", re.I),
    "en": re.compile(r"\b(not|no|never|without|cannot|can't|won't|don't|doesn't|"
                     r"isn't|aren't|didn't|nothing|nobody)\b", re.I),
    "de": re.compile(r"\b(nicht|kein\w*|nie|niemals|ohne)\b", re.I),
}


def _fold(text: str) -> str:
    """Malé písmená, bez diakritiky a interpunkcie - stabilné porovnanie."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"[^\w\s]", " ", text.lower())
    return " ".join(text.split())


def _numbers(text: str) -> set[str]:
    return {m.group(0).replace(",", ".") for m in NUM_RE.finditer(text or "")}


def _has_any(forms: tuple[str, ...], folded_text: str) -> bool:
    for form in forms:
        needle = _fold(form)
        if needle and re.search(rf"\b{re.escape(needle)}\b", folded_text):
            return True
    return False


def _hits(text: str, lang: str, table) -> list[int]:
    folded = _fold(text)
    entries = table.get(lang, ())
    return [i for i, forms in enumerate(entries) if _has_any(forms, folded)]


def check(src_text: str, tgt_text: str, src_lang: str, tgt_lang: str) -> list[str]:
    """Vráti zoznam problémov; prázdny zoznam = preklad je v poriadku."""
    problems: list[str] = []
    if not (src_text or "").strip() or not (tgt_text or "").strip():
        return ["prázdny text"]

    for number in _numbers(src_text) - _numbers(tgt_text):
        problems.append(f"číslo {number} chýba")

    for table, label in ((WEEKDAYS, "deň"), (MONTHS, "mesiac")):
        target_forms = table.get(tgt_lang, ())
        folded_tgt = _fold(tgt_text)
        for idx in _hits(src_text, src_lang, table):
            if idx >= len(target_forms):
                continue
            if not _has_any(target_forms[idx], folded_tgt):
                problems.append(f"{label} „{table[src_lang][idx][0]}\" chýba")

    src_neg = bool(NEGATION.get(src_lang, NEGATION["en"]).search(src_text or ""))
    tgt_neg = bool(NEGATION.get(tgt_lang, NEGATION["en"]).search(tgt_text or ""))
    if src_neg and not tgt_neg:
        problems.append("stratila sa negácia")
    if tgt_neg and not src_neg:
        problems.append("pribudla negácia")

    return problems


def hint(problems: list[str]) -> str:
    """Pokyn pre druhý pokus prekladu."""
    if not problems:
        return ""
    items = "; ".join(problems)
    return ("The previous translation lost or changed important information: "
            f"{items}. Translate again and keep every number, date, weekday, month, "
            "name and the negation exactly.")

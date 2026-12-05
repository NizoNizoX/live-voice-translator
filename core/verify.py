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

#: číslo aj s oddelovačmi: „1 200", „1.200,50", „1,200.50"
NUM_RE = re.compile(r"\d[\d\s\u00a0.,]*\d|\d")

#: jazyky, kde je desatinná čiarka a bodka/medzera oddeľuje tisíce
COMMA_DECIMAL = {"sk", "cs", "de"}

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
    # vzory sú bez diakritiky, lebo hľadáme v `_fold()` texte
    "sk": re.compile(r"\b(nie|nemoz\w*|nebud\w*|nema\w*|nikdy|ziadn\w*|bez)\b"),
    "cs": re.compile(r"\b(ne|neni|nemuz\w*|nebud\w*|nikdy|zadn\w*|bez)\b"),
    "en": re.compile(r"\b(not|no(?!\s+(?:problem|worries|worry|thanks|thank|doubt))"
                     r"|never|without|cannot|can t|won t|don t|doesn t|"
                     r"isn t|aren t|didn t|nothing|nobody)\b"),
    "de": re.compile(r"\b(nicht|kein\w*|nie|niemals|ohne)\b"),
}


#: zdvorilostné frázy, ktoré obsahujú slovo negácie, ale nič nepopierajú.
#: Odstraňujú sa z textu skôr, než sa hľadá negácia - inak „No problem"
#: a „Žiadny problém" vyzerajú ako pribudnutá negácia a platí sa oprava.
COURTESY = {
    "sk": ("ziadny problem", "ziadne problemy", "nie je problem", "ziadna starost",
           "nie dakujem", "nie diky", "nie, dakujem"),
    "en": ("no problem", "no problems", "no worries", "no worry", "no doubt",
           "no thanks", "no thank you", "no way", "no rush"),
    "cs": ("zadny problem", "zadne problemy", "neni problem", "ne dekuji"),
    "de": ("kein problem", "keine ursache", "nein danke"),
}

#: frázy, ktoré sa odstraňujú len vtedy, keď tvoria celú vetu. „No way" ako
#: samostatná replika nič nepopiera, ale „there is no way to do it" áno.
STANDALONE_ONLY = {"no way", "no rush", "nie dakujem", "nie, dakujem"}


def _strip_courtesy(text: str, *langs: str) -> str:
    """Odstráni zdvorilostné frázy; berie jazyky zdroja AJ cieľa.

    Asymetria bola reálna chyba: „No, thanks." sa v angličtine odstránilo,
    ale slovenské „Nie, ďakujem." v cieli nie — a kontrolór hlásil
    „pribudla negácia" na správnom preklade.
    """
    folded = _fold(text)
    phrases: list[str] = []
    for lang in langs or ("en",):
        phrases.extend(COURTESY.get(lang, ()))
    for phrase in dict.fromkeys(phrases):
        if phrase in STANDALONE_ONLY:
            if folded.strip(" .!?") == phrase:
                return ""
            continue
        folded = re.sub(rf"\b{re.escape(phrase)}\b", " ", folded)
    return folded


def _fold(text: str) -> str:
    """Malé písmená, bez diakritiky a interpunkcie - stabilné porovnanie."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"[^\w\s]", " ", text.lower())
    return " ".join(text.split())


def _canon_number(token: str, lang: str) -> str:
    """Kanonický tvar čísla podľa jazyka zadania.

    „1 200", „1.200", „1,200" a „1200" sú to isté číslo, ale pravidlá sa
    medzi jazykmi líšia: v slovenčine je „1.200" tisícovka, v angličtine
    desatinné číslo. Bez toho kontrolór hlási stratu čísla tam, kde nič
    nestratilo — a každý taký poplach je platený opravný preklad.
    """
    tok = token.replace("\u00a0", "").replace(" ", "")
    digits = re.sub(r"\D", "", tok)
    if not digits:
        return tok

    if lang in COMMA_DECIMAL:
        # 1.200 / 1.200,50 / 1 200  (desatinná čiarka)
        strict = re.fullmatch(r"(\d{1,3}(?:[.]\d{3})+)(?:,(\d+))?", tok)
        if strict:
            whole = strict.group(1).replace(".", "")
            return f"{whole}.{strict.group(2)}" if strict.group(2) else whole
        simple = re.fullmatch(r"\d+(?:,(\d+))?", tok)
        if simple:
            return f"{tok.split(',')[0]}.{simple.group(1)}" if simple.group(1) else tok
    else:
        # 1,200 / 1,200.50  (desatinná bodka)
        strict = re.fullmatch(r"(\d{1,3}(?:,\d{3})+)(?:\.(\d+))?", tok)
        if strict:
            whole = strict.group(1).replace(",", "")
            return f"{whole}.{strict.group(2)}" if strict.group(2) else whole
        simple = re.fullmatch(r"\d+(?:\.(\d+))?", tok)
        if simple:
            return tok

    # neurčitý tvar („1,2,3") - porovnávaj len číslice, nech sa nehádame o štýl
    return digits


def _numbers(text: str, lang: str) -> set[str]:
    return {_canon_number(m.group(0), lang) for m in NUM_RE.finditer(text or "")}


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

    for number in _numbers(src_text, src_lang) - _numbers(tgt_text, tgt_lang):
        problems.append(f"číslo {number} chýba")

    for table, label in ((WEEKDAYS, "deň"), (MONTHS, "mesiac")):
        target_forms = table.get(tgt_lang, ())
        folded_tgt = _fold(tgt_text)
        for idx in _hits(src_text, src_lang, table):
            if idx >= len(target_forms):
                continue
            if not _has_any(target_forms[idx], folded_tgt):
                problems.append(f"{label} „{table[src_lang][idx][0]}\" chýba")

    src_plain = _strip_courtesy(src_text or "", src_lang, tgt_lang)
    tgt_plain = _strip_courtesy(tgt_text or "", tgt_lang, src_lang)
    src_neg = bool(NEGATION.get(src_lang, NEGATION["en"]).search(src_plain))
    tgt_neg = bool(NEGATION.get(tgt_lang, NEGATION["en"]).search(tgt_plain))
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

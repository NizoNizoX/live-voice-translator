"""Potlačenie ozveny: appka nemá prekladať to, čo práve sama prehrala.

Typický scenár z praxe: kanál 2 prehrá slovenský preklad do slúchadiel,
mikrofón tých istých slúchadiel (kanál 1) ho zachytí a Whisper prepíše ako
novú výpoveď. Výsledok je slučka „Ďakujem za pozornosť" donekonečna.

Riešenie nie je utlmiť mikrofón (človek môže práve hovoriť), ale porovnať
prepis s tým, čo iný kanál prehral v posledných sekundách. Zhoda na úrovni
normalizovaného textu znamená ozvenu.
"""
from __future__ import annotations

import threading
import time
import unicodedata
from difflib import SequenceMatcher

#: ako dlho po prehraní sa text ešte považuje za ozvenu
WINDOW_SEC = 12.0
#: podobnosť, od ktorej ide o ten istý text (0-1)
SIMILARITY = 0.82


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return " ".join("".join(ch for ch in text.lower() if ch.isalnum() or ch.isspace()).split())


class EchoGuard:
    """Pamäť toho, čo appka sama prehrala (spoločná pre všetky kanály)."""

    def __init__(self, window: float = WINDOW_SEC, similarity: float = SIMILARITY) -> None:
        self.window = float(window)
        self.similarity = float(similarity)
        self._lock = threading.Lock()
        self._spoken: list[tuple[float, str, str]] = []      # (čas, kanál, text)

    def register(self, channel: str, text: str, duration: float = 0.0) -> None:
        """Zapamätá prehraný text; platí `duration + window` od tejto chvíle.

        Volá sa až v okamihu, keď zvuk naozaj začína hrať (nie pri zaradení do
        fronty) a s dĺžkou zvuku: veta, ktorá znie 7 s, je počuť ešte po svojom
        skončení. Bez toho guard pri fronte zabudne skôr, než sa veta prehrá.
        """
        norm = _norm(text)
        if len(norm) < 4:
            return
        now = time.monotonic()
        expiry = now + max(0.0, float(duration)) + self.window
        with self._lock:
            self._spoken.append((expiry, channel, norm))
            self._spoken = [x for x in self._spoken if x[0] >= now][-40:]

    def unregister(self, channel: str, text: str) -> None:
        """Zabudne text, ktorý sa napokon neprehral (zariadenie zlyhalo).

        Bez toho by v pamäti zostala veta, ktorú nikto nepočul, a skutočná
        replika protistrany s rovnakým textom by sa zahodila ako ozvena.
        """
        norm = _norm(text)
        if len(norm) < 4:
            return
        with self._lock:
            self._spoken = [x for x in self._spoken if not (x[1] == channel and x[2] == norm)]

    def is_echo(self, channel: str, text: str) -> bool:
        """True = text je ozvena prehratia z INÉHO kanála."""
        norm = _norm(text)
        if len(norm) < 4:
            return False
        now = time.monotonic()
        with self._lock:
            self._spoken = [x for x in self._spoken if x[0] >= now]
            recent = [(t, ch, txt) for t, ch, txt in self._spoken if ch != channel]
        for _t, _ch, spoken in recent:
            if norm == spoken:
                return True
            if SequenceMatcher(None, norm, spoken).ratio() >= self.similarity:
                return True
            # ozvena býva aj skrátená: "ďakujem" vs "ďakujem za pozornosť"
            if len(norm) >= 6 and (norm in spoken or spoken in norm):
                return True
        return False

    def clear(self) -> None:
        with self._lock:
            self._spoken.clear()


class RepeatGuard:
    """Zachytí slučku Whisperu: tá istá fráza stále dookola.

    Whisper na tichu alebo šume opakuje naučené frázy ("Ďakujem za pozornosť.")
    aj keď sa nič nepovie. Ak sa rovnaký text vráti trikrát v okne, ďalšie
    výskyty sa zahadzujú.
    """

    def __init__(self, window: float = 15.0, limit: int = 3) -> None:
        self.window = float(window)
        self.limit = int(limit)
        self._lock = threading.Lock()
        self._seen: dict[str, list[float]] = {}

    def is_repeat(self, channel: str, text: str) -> bool:
        """Len sa pýta, nič nezapisuje - inak by sa počítali aj zahodené vety."""
        norm = _norm(text)
        if len(norm) < 4:
            return False
        now = time.monotonic()
        key = f"{channel}|{norm}"
        with self._lock:
            times = [t for t in self._seen.get(key, []) if now - t <= self.window]
        return len(times) >= self.limit

    def record(self, channel: str, text: str) -> None:
        """Zapíše výpoveď, ktorá naozaj prešla do prekladu.

        Počítať aj zahodené výpovede znamená, že človek, ktorý tú istú vetu
        zopakuje štyrikrát (napr. keď ho protistrana nepočuje), je od štvrtého
        razu umlčaný - hoci slučka neexistuje.
        """
        norm = _norm(text)
        if len(norm) < 4:
            return
        now = time.monotonic()
        key = f"{channel}|{norm}"
        with self._lock:
            times = [t for t in self._seen.get(key, []) if now - t <= self.window]
            times.append(now)
            self._seen[key] = times
            if len(self._seen) > 200:
                self._seen = {k: v for k, v in self._seen.items() if v and now - v[-1] <= self.window}

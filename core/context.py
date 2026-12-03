"""Pamäť dialógu pre preklad: kontext posledných replík.

Bez kontextu nemá model čo dosadiť do „pošli mi to" alebo „súhlasím".
Buffer drží len **originálne prepisy** (nie preklady) — model si z dvojjazyčnej
histórie odvodí zámená, ale nezdedí vlastné prekladateľské chyby.

Zdieľa sa medzi oboma kanálmi: kanál 1 hovorí po slovensky, kanál 2 po anglicky,
takže história je prirodzene dvojjazyčná.
"""
from __future__ import annotations

import threading
import time
from collections import deque

#: koľko posledných replík ide do promptu (Carbon: 6 = ~150-200 tokenov)
MAX_TURNS = 6
#: po dlhšej pauze je to už iná téma - história sa zahodí
TTL_SEC = 60.0


class DialogueContext:
    def __init__(self, max_turns: int = MAX_TURNS, ttl: float = TTL_SEC) -> None:
        self.max_turns = int(max_turns)
        self.ttl = float(ttl)
        self._lock = threading.Lock()
        self._turns: deque[tuple[float, str, str]] = deque(maxlen=self.max_turns)
        self._last_add = 0.0

    def add(self, lang: str, text: str) -> None:
        """Zapamätá prepis výpovede (pôvodný jazyk, nie preklad)."""
        text = (text or "").strip()
        if len(text) < 2:
            return
        now = time.monotonic()
        with self._lock:
            if self._last_add and now - self._last_add > self.ttl:
                self._turns.clear()          # nová téma
            self._turns.append((now, lang, text))
            self._last_add = now

    def history(self) -> str:
        """Blok pre prompt, napr. '[SK]: Ahoj\\n[EN]: Hello'."""
        now = time.monotonic()
        with self._lock:
            if self._last_add and now - self._last_add > self.ttl:
                self._turns.clear()
            turns = [(lang, text) for ts, lang, text in self._turns if now - ts <= self.ttl]
        return "\n".join(f"[{lang.upper()}]: {text}" for lang, text in turns)

    def last_text(self, lang: str | None = None, max_chars: int = 120) -> str:
        """Posledný prepis pre Whisper `prompt` - napovie mená a termíny.

        `lang` je dôležitý: nápoveda z iného jazyka pôsobí proti prepisu.
        """
        with self._lock:
            turns = [t for t in self._turns if lang is None or t[1] == lang]
            if not turns:
                return ""
            text = turns[-1][2].strip()
        return text[-max_chars:] if len(text) > max_chars else text

    def clear(self) -> None:
        with self._lock:
            self._turns.clear()
            self._last_add = 0.0

    def __len__(self) -> int:
        with self._lock:
            return len(self._turns)

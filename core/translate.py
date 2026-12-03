"""Preklad textu: Gemini 4 Hydrogen (default) alebo DeepSeek.

Hydrogen je pri rovnakej kvalite rýchlejší a lacnejší; DeepSeek zostáva ako
záložná cesta, keď Gemini zlyhá (limit, výpadok).
"""
from __future__ import annotations

import re

import requests

from .settings import LANGS, api_key

BASE_URL = "https://api.deepseek.com/v1"
MODEL = "deepseek-chat"

GEMINI_URL = ("https://generativelanguage.googleapis.com/v1beta/models/"
              "{model}:generateContent?key={key}")
GEMINI_MODEL = "gemini-4-hydrogen"


class TranslateError(RuntimeError):
    pass


def _clean(text: str) -> str:
    text = text.strip()
    # model občas zabalí odpoveď do úvodzoviek alebo pridá "Translation:"
    text = re.sub(r"^(translation|preklad)\s*:\s*", "", text, flags=re.IGNORECASE)
    if len(text) > 1 and text[0] in "\"„“'" and text[-1] in "\"“”'":
        text = text[1:-1].strip()
    return text


class DeepSeekTranslator:
    SYSTEM = (
        "You are a simultaneous interpreter. Translate the user's text from {src} to {tgt}. "
        "Keep the meaning, tone and named entities exactly. Output ONLY the translation - "
        "no quotes, no notes, no explanations. If the text is already in {tgt}, return it unchanged. "
        "Never answer the content, never add anything."
    )

    def __init__(self, key: str | None = None, base_url: str = BASE_URL, model: str = MODEL, timeout: int = 20):
        self.key = (key if key is not None else api_key("DEEPSEEK_API_KEY")).strip()
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout

    def translate(self, text: str, src: str = "sk", tgt: str = "en") -> str:
        text = (text or "").strip()
        if not text:
            return ""
        if not self.key:
            raise TranslateError("Chýba DEEPSEEK_API_KEY (doplň ho do .env v koreni projektu).")

        payload = {
            "model": self.model,
            "messages": [
                {
                    "role": "system",
                    "content": self.SYSTEM.format(
                        src=LANGS.get(src, src), tgt=LANGS.get(tgt, tgt)
                    ),
                },
                {"role": "user", "content": text},
            ],
            "temperature": 0.2,
            "max_tokens": 800,
            "stream": False,
        }
        try:
            res = requests.post(
                f"{self.base_url}/chat/completions",
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {self.key}",
                },
                json=payload,
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise TranslateError(f"Preklad: spojenie zlyhalo ({exc})") from exc

        if res.status_code != 200:
            raise TranslateError(f"Preklad HTTP {res.status_code}: {res.text[:200]}")
        try:
            content = res.json()["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, ValueError, TypeError) as exc:
            raise TranslateError("Preklad: nečakaná odpoveď API.") from exc
        return _clean(content)


class GeminiTranslator:
    """Preklad cez Gemini 4 Hydrogen (bez uvažovania - pri preklade zdržuje)."""

    SYSTEM = (
        "You are a simultaneous interpreter in a live conversation. "
        "Translate the text from {src} to {tgt}. "
        "Rules: keep the meaning, tone, numbers, names and units exactly; do not explain, "
        "do not answer the content, do not add or omit information; keep short answers short "
        "(a one-word reply stays one word); if the text is already in {tgt}, return it unchanged. "
        "Output only the translation."
    )

    def __init__(self, key: str | None = None, model: str = GEMINI_MODEL,
                 timeout: int = 20, thinking: int = 0) -> None:
        self.key = (key if key is not None else api_key("GOOGLE_API_KEY")).strip()
        self.model = model
        self.timeout = timeout
        self.thinking = int(thinking)

    def translate(self, text: str, src: str = "sk", tgt: str = "en") -> str:
        text = (text or "").strip()
        if not text:
            return ""
        if not self.key:
            raise TranslateError("Chýba GOOGLE_API_KEY (doplň ho do .env v koreni projektu).")

        # thinking sa musí vypnúť explicitne (budget 0): inak si model vezme
        # celý maxOutputTokens na uvažovanie a vráti prázdny text
        generation = {"temperature": 0.1, "maxOutputTokens": 800,
                      "thinkingConfig": {"thinkingBudget": self.thinking}}
        payload = {
            "systemInstruction": {"parts": [{"text": self.SYSTEM.format(
                src=LANGS.get(src, src), tgt=LANGS.get(tgt, tgt))}]},
            "contents": [{"role": "user", "parts": [{"text": text}]}],
            "generationConfig": generation,
        }
        url = GEMINI_URL.format(model=self.model, key=self.key)
        try:
            res = requests.post(url, json=payload, timeout=self.timeout,
                                headers={"Content-Type": "application/json"})
        except requests.RequestException as exc:
            raise TranslateError(f"Preklad: spojenie zlyhalo ({exc})") from exc
        if res.status_code != 200:
            raise TranslateError(f"Preklad HTTP {res.status_code}: {res.text[:200]}")
        try:
            candidate = res.json()["candidates"][0]
            parts = candidate.get("content", {}).get("parts", [])
            content = "".join(p.get("text", "") for p in parts)
        except (KeyError, IndexError, ValueError, TypeError) as exc:
            raise TranslateError("Preklad: nečakaná odpoveď API.") from exc
        if not content.strip():
            raise TranslateError(f"Preklad: prázdna odpoveď (finish={candidate.get('finishReason')}).")
        return _clean(content)


class FallbackTranslator:
    """Skúsi prvý prekladač, pri chybe druhý (napr. Gemini limit -> DeepSeek)."""

    def __init__(self, primary, backup=None, on_warn=None) -> None:
        self.primary = primary
        self.backup = backup
        self.on_warn = on_warn

    def translate(self, text: str, src: str = "sk", tgt: str = "en") -> str:
        try:
            return self.primary.translate(text, src, tgt)
        except TranslateError as exc:
            if self.backup is None:
                raise
            if self.on_warn:
                self.on_warn(f"Preklad: {exc} -> skúšam záložný model")
            return self.backup.translate(text, src, tgt)


def make_translator(cfg: dict | None = None, on_warn=None):
    """Podľa konfigurácie: `translator_backend` = gemini | deepseek | auto."""
    cfg = cfg or {}
    backend = str(cfg.get("translator_backend", "gemini")).lower()
    gemini = GeminiTranslator(model=cfg.get("translator_model", GEMINI_MODEL))
    deepseek = DeepSeekTranslator()
    if backend == "deepseek":
        return deepseek
    if backend == "gemini":
        return FallbackTranslator(gemini, deepseek, on_warn)
    return FallbackTranslator(gemini, deepseek, on_warn)

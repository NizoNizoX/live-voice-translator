"""Preklad textu cez DeepSeek chat completions."""
from __future__ import annotations

import re

import requests

from .settings import LANGS, api_key

BASE_URL = "https://api.deepseek.com/v1"
MODEL = "deepseek-chat"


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

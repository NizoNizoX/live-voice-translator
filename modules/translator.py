import os
import requests
import json
import logging

class DeepSeekTranslator:
    def __init__(self, api_key=None, base_url="https://api.deepseek.com/v1"):
        self.api_key = api_key or os.getenv("DEEPSEEK_API_KEY")
        self.base_url = base_url
        self.headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}"
        }

    def translate(self, text: str, source_lang="Slovak", target_lang="English") -> str:
        if not self.api_key:
            logging.error("DEEPSEEK_API_KEY is not set!")
            return "[API Key Missing]"

        prompt = f"Translate the following text from {source_lang} to {target_lang}. Provide ONLY the direct translation, no explanations, no extra text."
        
        payload = {
            "model": "deepseek-chat",
            "messages": [
                {"role": "system", "content": prompt},
                {"role": "user", "content": text}
            ],
            "temperature": 0.3
        }

        try:
            response = requests.post(f"{self.base_url}/chat/completions", headers=self.headers, json=payload, timeout=5)
            if response.status_code == 200:
                result = response.json()
                translated = result["choices"][0]["message"]["content"].strip()
                return translated
            else:
                logging.error(f"DeepSeek API error {response.status_code}: {response.text}")
                return "[Translation Error]"
        except Exception as e:
            logging.error(f"Translation exception: {e}")
            return "[Translation Exception]"

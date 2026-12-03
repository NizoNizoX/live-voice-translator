### Kritické

**1. `core/pipeline.py:86` — `VoicePipeline.process` (chýba ošetrenie `TTSError` a `on_play` v režime bypass)**
V bypass režime nie je volanie `tts_mod.play` chránené blokom `try/except TTSError` (pri výpadku audio zariadenia spadne celé pracovné vlákno kanála). Navyše sa nevolá `on_play`, takže loopback kanál nepozastaví odposluch počas prehrávania na reproduktory/slúchadlá a vytvorí spätnú slučku.
```diff
         if bypass:
             emit("play", "Bypass: prehrávam pôvodný zvuk bez prekladu")
             t0 = time.perf_counter()
-            res.t_play = tts_mod.play(audio, samplerate, out_device, gain=gain)
+            if on_play:
+                on_play(res.duration)
+            try:
+                res.t_play = tts_mod.play(audio, samplerate, out_device, gain=gain) if play_audio else 0.0
+            except TTSError as exc:
+                emit("error", str(exc)); res.warnings.append(str(exc)); return res
             res.bypassed = True
```

**2. `core/tts.py:70` — `_fit_rate` (zlyhanie prehrávania pri `device=None`)**
Ak používateľ ponechá predvolené výstupné zariadenie (`device=None`) a WASAPI odmietne 24 kHz z Edge TTS, podmienka `if device is None:` okamžite vráti pôvodných 24 kHz bez prevzorkovania a následný `sd.OutputStream` zlyhá s `Invalid sample rate`. `sd.query_devices(None, "output")` pritom vráti predvolené výstupné zariadenie korektne.
```diff
     except Exception:
         pass
-    if device is None:
-        return samples, samplerate
     try:
-        native = int(sd.query_devices(device)["default_samplerate"])
+        info = sd.query_devices(device, "output") if device is None else sd.query_devices(device)
+        native = int(info["default_samplerate"])
     except Exception:
```

---

### Stredné

**3. `core/stt.py:182` — `LocalSTT._load` (zdieľaný singleton ignoruje `self.size`)**
`LocalSTT._model` je triedny atribút bez kontroly veľkosti modelu. Ak sa v procese počas behu zmení konfigurácia `model_size` a vytvorí sa nová inštancia `LocalSTT`, naďalej sa potichu používa starý načítaný model.
```diff
     _model = None
+    _model_size: str | None = None
     _lock = threading.Lock()
...
         with LocalSTT._lock:
-            if LocalSTT._model is None:
+            if LocalSTT._model is None or LocalSTT._model_size != self.size:
                 LocalSTT._model = WhisperModel(self.size, device="cpu",
                                                compute_type="int8", cpu_threads=self.threads)
+                LocalSTT._model_size = self.size
             return LocalSTT._model
```

**4. `core/stt.py:213` — `STTEngine.transcribe` (data race na `self.last_backend`)**
Inštancia `STTEngine` je zdieľaná oboma kanálmi (vláknami). Kým `VoicePipeline` si chráni vlastný `_last_backend` zámkom, čítanie a zápis `self.stt.last_backend` prebieha bez synchronizácie, takže jeden kanál môže prepísať stav druhému tesne pred kontrolou v `pipeline.py:100`.
```diff
-    def transcribe(self, audio: np.ndarray, samplerate: int, language: str = "sk") -> str:
+    def transcribe_with_backend(self, audio: np.ndarray, samplerate: int, language: str = "sk") -> tuple[str, str]:
         if self.provider == "local" and self.local is not None:
-            self.last_backend = "local"
-            return self.local.transcribe(audio, samplerate, language)
+            return self.local.transcribe(audio, samplerate, language), "local"
```
*(a v `transcribe()` len delegovať alebo vrátiť `backend` priamo do `pipeline.py`).*

**5. `core/filters.py:47` — `_content` a `is_tiny` (zahadzovanie krátkych plnovýznamových odpovedí)**
`_content` odfiltruje jednopísmenkové slová a `is_tiny` vyžaduje aspoň 3 písmená. Bežné reálne odpovede v hovore ako `"No"`, `"Áno"` -> `"ano"` (prejde), ale `"Nie"` (prejde), avšak anglické `"No"`, `"Go"`, `"I am"` (`"am"` = 2 písmená), `"We go"` (`"wego"` = 4, ale `"I go"` -> `"go"` = 2 písmená) alebo `"Ja"` (DE/SK = 2 písmená) sú vždy vyhodnotené ako `is_tiny == True` a zahodené bez prekladu.
```diff
 def is_tiny(text: str) -> bool:
     """Úlomky bez informácie ("S.", "It's", "ok") - zahadzujú sa vždy."""
-    letters = sum(1 for ch in _content(text) if ch.isalpha())
-    return letters < 3
+    norm = normalise(text)
+    letters = sum(1 for ch in norm if ch.isalpha())
+    return letters < 2 or norm in {"it s", "ok"}
```

---

### Nízke

**6. `core/translate.py:79` — `DeepSeekTranslator.translate` (`TypeError` pri `content: null`)**
OpenAI-kompatibilné API (vrátane DeepSeek pri content-filtri) môže vrátiť `"content": null`. Volanie `_clean(None)` vyhodí neošetrený `AttributeError` na `text.strip()` namiesto `TranslateError`.
```diff
         try:
-            content = res.json()["choices"][0]["message"]["content"]
+            content = res.json()["choices"][0]["message"]["content"] or ""
         except (KeyError, IndexError, ValueError, TypeError) as exc:
```
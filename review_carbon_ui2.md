### Kritické

**windows_gui.py:227** (`ChannelRunner._work_loop`)
Pri reštarte kanála (napr. zmena comba počas prebiehajúceho API volania) môže staré vlákno `_work_loop` prekročiť 4s join timeout v `stop()`. Keďže číta konfiguračné atribúty (`self.out_index`, `self.voice`, `self.src_lang`, `self.echo_risk`) priamo z `self`, pri spracovaní starého záznamu použije už novú konfiguráciu, alebo prepíše výstup do novo zvoleného zariadenia súčasne s novým vláknom.
```diff
--- a/windows_gui.py
+++ b/windows_gui.py
@@ -165,4 +165,5 @@
         self.listener = listener
+        cfg = (self.src_lang, self.voice, self.out_index, self.echo_risk)
         self.thread = threading.Thread(target=self._listen_loop, args=(listener, q, stop_ev),
                                        daemon=True)
-        self.worker = threading.Thread(target=self._work_loop, args=(listener, q, stop_ev),
+        self.worker = threading.Thread(target=self._work_loop, args=(listener, q, stop_ev, cfg),
                                        daemon=True)
@@ -214,3 +215,4 @@
     def _work_loop(self, listener: Listener, q: queue.Queue,
-                   stop_ev: threading.Event) -> None:
+                   stop_ev: threading.Event, cfg: tuple) -> None:
+        src_lang, voice, out_index, echo_risk = cfg
         while not stop_ev.is_set():
@@ -228,7 +230,7 @@
             on_play = None
-            if self.echo_risk:
+            if echo_risk:
                 on_play = lambda dur, l=listener: l.mute_for(dur + 0.25)  # noqa: E731
             try:
                 res = self.pipeline.process(
-                    utterance.audio, utterance.samplerate, self.src_lang, self.voice,
-                    self.out_index,
+                    utterance.audio, utterance.samplerate, src_lang, voice,
+                    out_index,
```

### Stredné

**windows_gui.py:275** (`ChannelRunner._passthrough_loop`)
Pri prevzorkovaní v bypass režime (`in_sr != out_sr`) sa `OutputStream` otvára s `blocksize=n`, kde `n` je počet vzoriek pre `in_sr`, nie `out_sr`. Pri rozdielnych frekvenciách (napr. 48 kHz loopback -> 16 kHz HFP výstup) má buffer výstupu nesprávnu dĺžku (150 ms namiesto 50 ms), čo spôsobuje zbytočnú latenciu a nekonzistentné blokovanie v `out.write()`.
```diff
--- a/windows_gui.py
+++ b/windows_gui.py
@@ -275,3 +275,4 @@
             n = max(1, int(in_sr * BLOCK_SEC))
+            out_n = max(1, int(out_sr * BLOCK_SEC))
             with sd.OutputStream(device=self.out_index, samplerate=out_sr, channels=1,
-                                 dtype="float32", blocksize=n) as out:
+                                 dtype="float32", blocksize=out_n) as out:
```

**windows_gui.py:569** (`MainWindow._apply_channel`)
Ak používateľ zmení len jazyk alebo hlas (`user=True`), kód prepíše v `self.cfg` aj vstupné a výstupné zariadenie aktuálne vybranou položkou v combe. Ak bolo pôvodné (napr. Bluetooth) zariadenie pri štarte odpojené a dočasne nahradené defaultom, zmena jazyka potichu a natrvalo prepíše pôvodné uložené zariadenie v konfigurácii touto náhradou.
```diff
--- a/windows_gui.py
+++ b/windows_gui.py
@@ -413,4 +413,5 @@
-            for widget in (in_combo, lang_combo, out_combo, voice_combo):
+            for kind, widget in (("dev", in_combo), ("cfg", lang_combo),
+                                 ("dev", out_combo), ("cfg", voice_combo)):
                 widget.currentIndexChanged.connect(
-                    lambda _=0, k=key: self._apply_channel(k, user=True))
+                    lambda _=0, k=key, kd=kind: self._apply_channel(k, user_dev=(kd == "dev")))
@@ -547,1 +548,1 @@
-    def _apply_channel(self, key: str, save: bool = True, user: bool = False) -> None:
+    def _apply_channel(self, key: str, save: bool = True, user_dev: bool = False) -> None:
@@ -569,1 +570,1 @@
-        if user:
+        if user_dev:
```

**windows_gui.py:290** (`ChannelRunner._passthrough_loop`)
Ak zápis do výstupného prúdu `out.write(...)` zlyhá (napr. fyzické odpojenie USB/Bluetooth slúchadiel za behu), výnimka sa ticho pohltí cez `break` a vlákno skončí bez odoslania udalosti `"dead"`. Indikátor stavu v GUI zostane svietiť na zeleno (`● beží`), hoci kanál už reálne nefunguje.
```diff
--- a/windows_gui.py
+++ b/windows_gui.py
@@ -288,4 +288,2 @@
-                    try:
-                        out.write(np.ascontiguousarray(block.reshape(-1, 1), dtype=np.float32))
-                    except Exception:
-                        break
+                    out.write(np.ascontiguousarray(block.reshape(-1, 1), dtype=np.float32))
```

### Nízke

**windows_gui.py:623** (`MainWindow._on_level`)
Keď stav VAD prejde zo `"speech"` alebo `"paused"` späť do `"idle"`, text a farba indikátora v GUI sa neaktualizujú. Na obrazovke tak zostane visieť starý stav (napr. `● reč ▮▮▮·····` alebo oranžové `● čaká`) počas celého nasledujúceho ticha až do ďalšej vety.
```diff
--- a/windows_gui.py
+++ b/windows_gui.py
@@ -623,4 +623,7 @@
         if state in ("speech", "paused"):
             label.setText(f"● {word} {meter}")
             label.setStyleSheet("color:#7dd3a0; font-weight:bold;" if state == "speech"
                                 else "color:#f5b455; font-weight:bold;")
+        elif state == "idle":
+            label.setText(f"● {word} {meter}")
+            label.setStyleSheet("color:#7dd3a0; font-weight:bold;")
```
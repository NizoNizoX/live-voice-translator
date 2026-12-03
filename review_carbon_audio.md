### Kritické

**core/loopback.py:67 (`LoopbackStream._run`)**
Vlákno v `LoopbackStream` volá Media Foundation / WASAPI cez `soundcard` bez inicializácie COM v danom vlákne (`CoInitialize`). Na Windows to v samostatnom Python vlákne pri práci s `soundcard` zhavaruje na `CO_E_NOTINITIALIZED` (alebo pri niektorých ovládačoch zamrzne).
```diff
     def _run(self) -> None:
+        import ctypes
+        ctypes.windll.ole32.CoInitializeEx(None, 0)
+        try:
         while not self._stop.is_set():
             try:
                 data = self._rec.record(numframes=self.block)
```
*(pozn.: párové `CoUninitialize()` dať do `finally:` na konci `_run`)*

---

### Stredné

**core/dsp.py:63 (`StreamingResampler.process`)**
Premenná `last = x.size - 1` sa rovná `block.size`, ale po spracovaní bloku sa v `self.prev` uchová iba 1 vzorka (posledná vzorka bloku na indexe `last`). Ak `self.phase` ukazuje do vnútra starého bloku a `step > block.size` (výrazný downsampling alebo veľmi krátky blok), `self.phase -= last` posunie fázu do záporných hodnôt namiesto zachovania správneho offsetu voči `x[0]`.
```diff
-        if count <= 0:
-            self.phase -= last
+        if self.phase > last:
+            self.phase -= block.size
             self.prev = float(block[-1])
             return np.zeros(0, dtype=np.float32)
```
*(zároveň v `init` nastaviť `self.phase = 1.0`, keďže `x[0]` je predchádzajúca vzorka z minulosti a prvá nová vzorka bloku leží až na indexe `1`)*

**core/listen.py:125 (`Listener._feed`)**
Pri umlčaní (`time.monotonic() < self._mute_until`) sa vyčistí `_buffer`, zhodí `_speaking` a vynuluje `_speech_len`, ale nevynuluje sa `self._silence`. Aj keď sa pri novom štarte reči nuluje, počas mute zostáva v nekonzistentnom stave a ak výpoveď práve prebiehala, zahodí sa bez odoslania doteraz nahratej časti (ak už presiahla `min_speech`).
```diff
         if time.monotonic() < self._mute_until:
             self._buffer.clear()
             self._speaking = False
             self._speech_len = 0.0
+            self._silence = 0.0
             self.state = "paused"
```

---

### Nízke

**core/listen.py:72 (`Listener.__init__`)**
Šumové dno pre RMS `self._noise_rms` sa inicializuje hodnotou `floor_floor` (čo je prah pre peak = `0.006`) namiesto `floor_rms` (`0.004`), čím je počiatočný RMS prah neúmerne zvýšený, kým nezačne klesať adaptáciou.
```diff
         self._noise = floor_floor
-        self._noise_rms = floor_floor
+        self._noise_rms = floor_rms
```

**core/devices.py:117 (`pick`)**
Smer (`input` vs `output`) pri výbere systémového defaultu sa určuje z `devices[0].is_input`. Ak má prvé zariadenie v zozname `outputs()` aj vstupné kanály (napr. duplexný virtuálny kábel alebo headset v WDM-KS/MME), `devices[0].is_input` bude `True` a funkcia vyberie predvolený mikrofón namiesto reproduktora.
```diff
     try:
-        kind = "input" if devices[0].is_input else "output"
+        kind = "output" if all(d.is_output for d in devices) and not all(d.is_input for d in devices) else "input"
         default_idx = sd.default.device[0 if kind == "input" else 1]
```
# Live Voice Translator

Windows appka na **obojsmerné simultánne tlmočenie** (*full-duplex speech-to-speech
translation*) — prekladá oba smery hovoru súčasne, bez tlačidiel na štart: počúva,
rozpozná reč, preloží a prehrá. Jediné tlačidlo prepína „prekladám" / „len presúvam zvuk".

> Terminológia: audio cesty sú oddelené (full-duplex), ale spracovanie je sériové —
> keď jeden kanál prehráva preklad, druhý sa radí za ním. Presnejšie je teda
> **quasi-simultánne obojsmerné tlmočenie** s oneskorením ~2 s.

```
Kanál 1:  mikrofón (SK) ──────────► Groq Whisper ► DeepSeek ► Edge TTS ─► CABLE Input ─► Teams počuje anglicky
Kanál 2:  Speakers [loopback] (EN) ► Groq Whisper ► DeepSeek ► Edge TTS ─► slúchadlá ─► ty počuješ po slovensky
```

## Čo to vie

| | |
|---|---|
| Kanály | dva nezávislé, oba bežia stále; každý má vlastný vstup, jazyk, hlas a výstup |
| Vstupy | mikrofóny, virtuálne káble aj **WASAPI loopback** každého reproduktora (netreba druhý kábel) |
| Jazyky | sk / en / de / cs na vstupe, jazyk výstupu určuje zvolený hlas |
| Hlasy | 10 neurónových hlasov Edge TTS (SK, EN-US, EN-GB, DE, CZ) |
| Bypass | jedno tlačidlo: vstup → výstup bez rozpoznávania a syntézy |
| VAD | reč sa delí podľa energie (peak aj RMS) s adaptívnym šumovým dnom |
| Filtrácia | halucinácie Whisperu sa zahadzujú podľa energie konkrétnej výpovede |
| Latencia | ~2 s od konca vety (STT 0,3 s · preklad 0,5–0,9 s · TTS 1,1 s) |

## Inštalácia

```bat
cd C:\Users\<user>\live-voice-translator
py -3.13 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

`.env` v koreni projektu (nie je v gite):

```
GROQ_API_KEY=...        # Whisper STT  (console.groq.com)
DEEPSEEK_API_KEY=...    # preklad      (platform.deepseek.com)
GOOGLE_API_KEY=...      # voliteľné: tools/gemini_review.py
```

## Spustenie

```bat
launch_gui.bat                 :: GUI (pythonw, bez konzoly)
run_cli.bat --list             :: zoznam audio zariadení
.venv\Scripts\python.exe cli_translator.py --sec 4   :: rýchly test mikrofónu z terminálu
```

Launchery čistia `PYTHONPATH` a spúšťajú Python s `-E -s`, aby si nevytiahol cudzí
`numpy` z iného prostredia (`DLL load failed ... Access is denied`).

## Zapojenie do Teams (Windows)

| kde | nastavenie |
|---|---|
| Teams → Reproduktor | `Speakers (Realtek)` — aby ho appka mohla čítať cez loopback |
| Teams → Mikrofón | `CABLE Output (VB-Audio Virtual Cable)` — sem appka posiela preklad |
| Appka, kanál 1 | vstup `Headset (…) [WASAPI]`, výstup `CABLE Input`, hlas EN |
| Appka, kanál 2 | vstup `Speakers (Realtek) [Loopback]`, výstup slúchadlá, hlas SK |

Platí: protistrana počuje angličtinu z kanála 1, ty počuješ slovenčinu v slúchadlách
ku angličtine z reproduktorov. Preklad a počúvanie idú po **rôznych** zariadeniach, takže
sa appka nikdy nenahrá sama.

> Loopback zachytí **všetko**, čo PC prehráva (hudba, notifikácie). Ak chceš izolovať len
> hovor, treba druhý kábel — VB-CABLE A+B (donateware, 15 $ + reboot) alebo VoiceMeeter.

## Ako sa rozhoduje, čo je reč

1. **VAD** (`core/listen.py`): blok je reč, keď prekročí prah **peak aj RMS** voči
   adaptívnemu šumovému dnu. Presety (`LISTEN_PRESETS` v `core/settings.py`):

   | preset | ticho = koniec vety | max dĺžka | min. reč |
   |---|---|---|---|
   | `fast` (default) | 0,35 s | 5 s | 0,30 s |
   | `balanced` | 0,45 s | 8 s | 0,35 s |
   | `calm` | 0,60 s | 12 s | 0,40 s |

2. **Whisper**: Groq vracia `verbose_json`; segmenty s `no_speech_prob > 0,55` alebo
   `avg_logprob < −1,0` sa zahadzujú.
3. **Filter halucinácií** (`core/filters.py`): známa fráza („thank you", „ďakujem",
   „subtitles by"…) sa zahodí len vtedy, keď výpoveď **nemala energiu reči**
   (`SPEECH_PEAK = 0,05`, `SPEECH_RMS = 0,008`). Hlasno povedané „ďakujem" prejde.
   Úlomky do 3 písmen sa zahadzujú vždy. Vypnutie: `"stt_filter_hallucinations": false`.

## Rozpoznávanie reči a cena

| | |
|---|---|
| model | Groq `whisper-large-v3-turbo`, `$0,04` za hodinu audia |
| minimálna fakturácia | **10 s na požiadavku** (krátke vety sú drahšie, než vyzerajú) |
| reálne | obojstranný hovor ≈ **7 centov na hodinu**, preklad ~5 centov na 1000 viet |
| free tier | 20 požiadaviek/min → appka má token bucket (`stt_max_per_minute`, default 18) |
| Developer tier | 400/min, 200 000/deň; appka nastavená na 120/min |
| výpadok | pri 429 sa čaká podľa `retry-after`; v režime `auto` sa prepne na **lokálny faster-whisper** (small, int8, CPU — pomalší a menej presný) |

## Overenie, že to naozaj funguje

```bat
.venv\Scripts\python.exe selftest.py                       :: TTS -> STT -> preklad -> TTS
.venv\Scripts\python.exe tools\vad_speech_test.py          :: ticho nesmie dať výpoveď, reč áno
.venv\Scripts\python.exe tools\halluc_test.py              :: filter halucinácií podľa energie
.venv\Scripts\python.exe tools\restart_storm_test.py       :: 3x štart -> žiadne duplicity
.venv\Scripts\python.exe tools\startup_once_test.py        :: kanály sa štartujú raz, nie dvakrát
.venv\Scripts\python.exe tools\review_fixes_test.py        :: konfigurácia, echo_risk, resampler
.venv\Scripts\python.exe tools\demo_listen.py              :: ukážka EN->SK cez reproduktory
```

Diagnostika audia (keď „mikrofón nejde"):

```bat
.venv\Scripts\python.exe tools\mic_diag.py                 :: stav endpointov, mute, úroveň
.venv\Scripts\python.exe tools\mic_diag.py --unmute "Headset" --level 90
.venv\Scripts\python.exe tools\mic_levels.py --seconds 20  :: živé úrovne viacerých vstupov
.venv\Scripts\python.exe tools\mic_record.py --seconds 8   :: uloží WAV + spektrum
.venv\Scripts\python.exe tools\mic_check.py                :: počká na reč, prepíše, preloží
```

## Časté problémy

| príznak | príčina / riešenie |
|---|---|
| v logu „Zahodené (energia peak …)" | ticho alebo šum; appka ho zámerne neprekladá |
| kanál „○ spadol" | zariadenie zmizlo (BT headset) alebo loopback zlyhal; daj *Obnoviť zariadenia* |
| mikrofón dáva nuly | úroveň vo Windows je nízko → `tools\mic_diag.py --unmute "Headset" --level 90` |
| BT headset nesníma | sníma **len cez WASAPI**; MME a DirectSound vracajú presne nuly |
| `STT HTTP 429` | vyčerpaný limit Groqu → zvýš `stt_max_per_minute` (plán) alebo použi `stt_provider: local` |
| prázdne okno / hneď sa zavrie | pozri `crash.log` v koreni projektu |

## Nastavenia

`translator_config.json` v koreni (negitovaný): zariadenia oboch kanálov
(`ch1_in`, `ch1_out`, `ch2_in`, `ch2_out` — názov + hostAPI, nie index), jazyky,
hlasy, `bypass`, `stt_provider` (`auto` / `groq` / `local`), `stt_max_per_minute`,
`stt_filter_hallucinations`.

## Štruktúra

```
windows_gui.py      PyQt6 okno: dva kanály, jedno tlačidlo, log
cli_translator.py   terminálová verzia pre rýchle testy
core/
  settings.py       .env, konfigurácia, jazyky, hlasy, presety VAD
  devices.py        zoznam zariadení a stabilné hľadanie podľa (názov, hostAPI)
  loopback.py       WASAPI loopback cez soundcard (bez druhého kábla)
  listen.py         VAD: delenie reči na výpovede (peak + RMS)
  filters.py        filter halucinácií podľa energie výpovede
  stt.py            Groq Whisper + lokálny faster-whisper, token bucket, 429
  translate.py      DeepSeek preklad
  tts.py            Edge TTS + prehratie (vlastný stream, prevzorkovanie)
  dsp.py            peak, FFT prevzorkovanie, StreamingResampler
  pipeline.py       poradie krokov, časy, hlášky
tools/              testy a diagnostika (viď vyššie)
selftest.py         end-to-end test bez mikrofónu
```

## Obmedzenia

- Preklad posiela text do cloudu (Groq + DeepSeek); lokálny je len fallback STT.
- Lokálny faster-whisper (small/int8) je ~2× pomalší než realtime a na slovenčine citeľne
  slabší — hodí sa na výpadok, nie ako hlavná cesta.
- Loopback nie je izolovaný od ostatných zvukov PC.
- Po odpojení BT headsetu treba dať *Obnoviť zariadenia*.
- Verzia je Windows-only (PortAudio + Media Foundation); telefónna verzia by bola nová appka.

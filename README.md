# Live Voice Translator

Obojsmerný hlasový prekladač pre Windows: dva kanály bežia stále, reč rozpozná,
preloží a prehrá protistrane. Jediné tlačidlo prepína **PREKLADÁM** / **LEN PRESÚVAM**.

```
Kanál 1   mikrofón (SK) ───────────► Whisper ► DeepSeek ► Edge TTS ─► CABLE Input ─► Teams počuje anglicky
Kanál 2   Speakers [loopback] (EN) ► Whisper ► DeepSeek ► Edge TTS ─► slúchadlá ───► ty počuješ po slovensky
```

Audio cesty sú oddelené, spracovanie je sériové — presnejšie je teda
**quasi-simultánne** tlmočenie s oneskorením ~2,3 s od konca vety.

## Čo to vie

| oblasť | správanie |
|---|---|
| kanály | dva nezávislé, oba bežia stále; každý má vlastný vstup, jazyk, hlas a výstup |
| vstupy | mikrofóny, virtuálne káble, **WASAPI loopback** ktoréhokoľvek reproduktora (netreba druhý kábel) |
| zoznam zariadení | WDM-KS sa nezobrazuje: sounddevice (blocking API) ho nevie otvoriť — `Blocking API not supported yet` |
| jazyky | sk / en / de / cs na vstupe; cieľový jazyk určuje zvolený hlas |
| hlasy | 10 neurónových hlasov Edge TTS (2 sk, 4 en, 2 de, 2 cs) |
| bypass | jedno tlačidlo: vstup → výstup bez rozpoznávania a syntézy |
| kontext | 6 replík / 60 s, zdieľané oboma kanálmi — drží nadväznosť dialógu |
| glosár | vlastné dvojice (`Kovostroj` → `Kovostroj`, `zmluva` → `contract`) |
| kontrola | čísla, dni, mesiace a negácia sa po preklade overujú; pri strate jeden opravný pokus |

## Ako sa rozhoduje, čo je reč

1. **VAD** (`core/listen.py`) — blok je reč, keď prekročí prah **peak aj RMS** voči
   adaptívnemu šumovému dnu. Krátke výpovede sa nezoberú, pričom `min_speech` sa meria
   na **čase, kedy bola naozaj energia** — jeden klik s tichom za ním výpoveď nevyrobí.

   | preset | ticho = koniec vety | max. dĺžka | min. reč |
   |---|---|---|---|
   | `fast` (default) | 0,35 s | 5 s | 0,30 s |
   | `balanced` | 0,45 s | 8 s | 0,35 s |
   | `calm` | 0,60 s | 12 s | 0,40 s |

   Pri dosiahnutí `max_len` sa reže v **najtichšom mieste** posledných 1,5 s
   (okno 50 ms = medzera medzi slovami), nie naslepo; zvyšok pokračuje do ďalšej
   výpovede. Tvrdý rez uprostred slova dával dva nepoužiteľné úlomky.

2. **Ticho sa neposiela do STT.** Pod `rms 0,007` ide o klik alebo šum, nie reč;
   nahrávka sa zahodí ešte pred volaním API — za halucináciu sa neplatí.

3. **Whisper** (`core/stt.py`) — Groq vracia `verbose_json`, segmenty sa zahadzujú podľa
   `no_speech_prob > 0,55`, `avg_logprob < −1,0` a `compression_ratio > 2,4`.
   Navyše **text nesmie trvať dlhšie než zvuk**: na 8 s ticha Whisper tvrdí segment
   `0,00 – 29,98 s`, čo je fyzikálne nemožné a celé sa to zahodí.

4. **Filter halucinácií** (`core/filters.py`) — známa fráza („thank you", „ďakujem",
   „subtitles by"…) sa zahodí len vtedy, keď výpoveď nemala energiu reči
   (`peak 0,05` **a** `rms 0,008`). Hlasno povedané „ďakujem" prejde.

## Ochrana proti slučke

| mechanizmus | čo rieši |
|---|---|
| `core/echo.py` — EchoGuard | text, ktorý appka prehrala, sa nesmie preložiť znovu; okno platí `duration + 12 s` od **skutočného prehratia** |
| `core/echo.py` — RepeatGuard | tá istá veta 3× za 15 s = slučka, nie človek |
| stíšenie mikrofónu | ak sú vstup a výstup to isté zariadenie (`Speakers (Realtek(R) Audio)` vs `Speakers (Realtek High Definition Audio)`), mikrofón sa na čas prehrávania stíši |
| `core/playback.py` | fronta 6 viet, najstaršia sa pri preplnení zahodí; callback prehratia ide s vetou, nie s frontou |

## Inštalácia

```bat
git clone https://github.com/NizoNizoX/live-voice-translator.git
cd live-voice-translator
py -3.13 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

`.env` v koreni (nie je v gite):

```
GROQ_API_KEY=...        # rozpoznávanie reči
DEEPSEEK_API_KEY=...    # preklad
GOOGLE_API_KEY=...      # voliteľné, len pre tools/gemini_review.py
```

## Spustenie

```bat
launch_gui.bat                                             :: GUI (pythonw, bez konzoly)
python app.py                                              :: to isté z konzoly
.venv\Scripts\python.exe cli_translator.py --list          :: zoznam audio zariadení
.venv\Scripts\python.exe cli_translator.py --sec 4         :: rýchly test mikrofónu
```

Launchery čistia `PYTHONPATH` a spúšťajú Python s `-E -s`, aby si nevytiahol cudzí
`numpy` z iného prostredia (`DLL load failed ... Access is denied`).

## Zapojenie do Teams

| kde | nastavenie |
|---|---|
| Teams → Reproduktor | `Speakers (Realtek)` — aby ho appka mohla čítať cez loopback |
| Teams → Mikrofón | `CABLE Output (VB-Audio Virtual Cable)` — sem appka posiela preklad |
| appka, kanál 1 | vstup `Headset (…) [WASAPI]`, výstup `CABLE Input`, hlas EN |
| appka, kanál 2 | vstup `Speakers (Realtek) [Loopback]`, výstup slúchadlá, hlas SK |

Protistrana počuje angličtinu z kanála 1, ty počuješ slovenčinu v slúchadlách.
Preklad a počúvanie idú po **rôznych** zariadeniach, takže sa appka nenahrá sama.

> Loopback zachytí **všetko**, čo PC prehráva (hudba, notifikácie). Izolovať len hovor
> vyžaduje druhý kábel — VB-CABLE A+B alebo VoiceMeeter.

## Latencia (merané, nie odhad)

| krok | čas |
|---|---|
| VAD — čakanie na koniec vety | 0,35 s |
| STT — Groq Whisper turbo | 0,30 s |
| preklad — DeepSeek | 0,57 s (medián) |
| TTS — Edge, prvé zvuky | 0,94 s (celé 1,14 s) |
| **spolu** | **≈ 2,3 s** |

Prehrávanie beží vo vlastnom vlákne, takže worker berie ďalšiu vetu hneď a nečaká
7 s na dohratie predošlej.

## Cena

| položka | hodnota |
|---|---|
| Groq `whisper-large-v3-turbo` | $0,04 / hodina audia, **minimum 10 s na požiadavku** |
| DeepSeek preklad | ~5 centov na 1000 viet |
| obojstranný hovor | rádovo **7 centov na hodinu** |
| tempo STT | vlastný bucket `stt_max_per_minute` = 120/min (platený Developer tier má 400/min) |
| výpadok / 429 | 30–60 s sa Groq vôbec nevolá a ide **lokálny faster-whisper** (small, int8, CPU) |

## Overenie, že to naozaj funguje

Hlavný test je **dialógový round-trip** bez mikrofónu a slúchadiel:
text → TTS → STT → preklad → TTS → STT → preklad → TTS → STT, s LLM sudcom
a kontrolórom strát.

```bat
.venv\Scripts\python.exe tools\dialog_test.py                            :: bežný dialóg, oba smery
.venv\Scripts\python.exe tools\dialog_test.py --dialogue film            :: filmové repliky, EN-first
.venv\Scripts\python.exe tools\dialog_test.py --noise 12 --rate +15%     :: šum a rýchlejšia reč
.venv\Scripts\python.exe selftest.py                                     :: STT -> preklad -> TTS
```

Namerané výsledky:

| test | výsledok |
|---|---|
| dialóg bez kontextu | 3/8 OK („Friday morning" → „5 a.m.") |
| dialóg s kontextom | 8/8 OK, tvrdý dialóg 32/32 |
| šum 12 dB SNR + reč o 15 % rýchlejšia | 16/16 OK |
| filmové repliky, 8 rôznych EN hlasov | 11/12 OK, 1 posun („a dve minúty" → „za 2 minúty") |

Ďalšie testy:

```bat
.venv\Scripts\python.exe tools\vad_segment_test.py      :: delenie viet, pokrytie reči, fragmenty
.venv\Scripts\python.exe tools\silence_cost_test.py     :: ticho nesmie zavolať platené STT
.venv\Scripts\python.exe tools\verify_test.py           :: kontrolór strát (čísla, dni, negácia)
.venv\Scripts\python.exe tools\verify_corpus_test.py    :: korpus: čo nesmie hlásiť a čo musí chytiť
.venv\Scripts\python.exe tools\same_device_test.py      :: rovnaké zariadenie podľa názvu
.venv\Scripts\python.exe tools\echo_register_test.py    :: ozvena sa registruje len pri prehratí
.venv\Scripts\python.exe tools\echo_test.py             :: ozvena a opakovaná fráza
.venv\Scripts\python.exe tools\playback_test.py         :: fronta prehrávania
.venv\Scripts\python.exe tools\startup_once_test.py     :: kanály sa štartujú raz
.venv\Scripts\python.exe tools\restart_storm_test.py    :: 3x štart bez duplicít
.venv\Scripts\python.exe tools\config_persist_test.py   :: zariadenia prežijú reštart
.venv\Scripts\python.exe tools\review_fixes2_test.py    :: ozvena, zariadenia, snapshot, preset
.venv\Scripts\python.exe tools\halluc_test.py           :: filter halucinácií
.venv\Scripts\python.exe tools\tts_latency_test.py      :: latencia syntézy
.venv\Scripts\python.exe tools\loopback_test.py         :: WASAPI loopback
.venv\Scripts\python.exe tools\devices_list_test.py    :: zoznam zariadení (--probe otvorí stream)
```

Diagnostika audia, keď „mikrofón nejde":

```bat
.venv\Scripts\python.exe tools\mic_diag.py                            :: stav endpointov, mute, úroveň
.venv\Scripts\python.exe tools\mic_diag.py --unmute "Headset" --level 90
.venv\Scripts\python.exe tools\mic_levels.py --seconds 20             :: živé úrovne vstupov
.venv\Scripts\python.exe tools\mic_record.py --seconds 8              :: WAV + spektrum
.venv\Scripts\python.exe tools\mic_check.py                           :: počká na reč, prepíše, preloží
```

## Nastavenia

`translator_config.json` v koreni (negitovaný):

| kľúč | význam |
|---|---|
| `ch1_in`, `ch1_out`, `ch2_in`, `ch2_out` | zariadenia ako názov + hostAPI (nie index) |
| `ch1_lang`, `ch1_voice`, `ch2_lang`, `ch2_voice` | jazyk a hlas kanála |
| `bypass` | `true` = len presúva zvuk |
| `listen_preset` | `fast` / `balanced` / `calm` |
| `stt_provider` | `auto` / `groq` / `local` |
| `stt_max_per_minute` | vlastné tempo STT (default 120) |
| `stt_filter_hallucinations` | filter známych fráz |
| `translator_backend` | `deepseek` (default) / `gemini` |
| `glossary` | `{"Kovostroj": "Kovostroj", "zmluva": "contract"}` |

## Štruktúra

```
windows_gui.py      PyQt6 okno: dva kanály, jedno tlačidlo, log, obnova zariadení
cli_translator.py   terminálová verzia (PTT medzerník) na rýchle testy
app.py              spúšťač GUI pre `python app.py`
selftest.py         end-to-end test bez mikrofónu
core/
  settings.py       .env, konfigurácia, jazyky, hlasy, VAD presety
  devices.py        zoznam zariadení a stabilné hľadanie podľa (názov, hostAPI)
  naming.py         „to isté zariadenie?" podľa názvu (bez PyQt6, testovateľné)
  loopback.py       WASAPI loopback cez soundcard
  listen.py         VAD: delenie reči na výpovede, rez v najtichšom mieste
  filters.py        filter halucinácií podľa energie výpovede
  echo.py           EchoGuard (čo appka prehrala) a RepeatGuard (slučka)
  stt.py            Groq Whisper + lokálny faster-whisper, bucket, 429 cooldown
  translate.py      DeepSeek / Gemini, prompt s históriou a glosárom
  context.py        pamäť dialógu (6 replík, 60 s)
  verify.py         kontrolór strát: čísla, dni, mesiace, negácia
  tts.py            Edge TTS, dekódovanie, prevzorkovanie, prehratie
  playback.py       fronta prehrávania vo vlastnom vlákne
  dsp.py            peak, RMS, FFT prevzorkovanie, StreamingResampler
  pipeline.py       poradie krokov, časy, hlášky, opravný pokus
tools/              testy a diagnostika (viď vyššie)
```

## Obmedzenia

- Preklad aj STT idú do cloudu (Groq, DeepSeek); lokálny je len fallback STT.
- Lokálny faster-whisper (small, int8) je pomalší než realtime a na slovenčine citeľne
  slabší — patrí na výpadok, nie ako hlavná cesta.
- Loopback nie je izolovaný od ostatných zvukov PC.
- S jedným káblom ide v danom okamihu len jeden smer; hovorenie cez seba (barge-in)
  nie je podporované.
- Po odpojení BT headsetu treba dať *Obnoviť zariadenia*.
- Testy používajú syntetický hlas Edge. Prízvuk, nepresná artikulácia a hovorenie
  cez seba v nich nie sú — to overí až nahrávka reálneho človeka.
- Windows-only (PortAudio + Media Foundation).

## YouTube (alebo film) s prekladom — dabing

Kábel sa používa ako „odbočka": YouTube hrá do kábla, appka ho odtiaľ číta a do
reproduktorov hovorí preklad. Originál pritom nepočuť — čistý dabing.

1. **Windows výstup** (ikona reproduktora) nastav na `CABLE Input (VB-Audio Virtual Cable)`.
2. **Kanál 1** odškrtni hlavičku — vypnutý kanál sa vôbec nespustí.
   Bez toho by kanál 1 písal do kábla, kanál 2 by ho čítal a prekladali by sa navzájom.
3. **Kanál 2**: vstup `CABLE Output (VB-Audio Virtual Cable) [Windows WASAPI]`,
   jazyk vstupu podľa videa (`English`), hlas slovenský, výstup `Speakers (Realtek(R) Audio)`.
4. Nechaj režim **PREKLADÁM**. Preklad ide do reproduktorov, video je ticho.

Späť na tlmočenie v Teams: kanál 1 zapni, jeho výstup nechaj `CABLE Input`,
Windows výstup prepni na reproduktory a kanál 2 vypni.

Cena: platí sa za každú rozpoznanú vetu (Groq + prekladač). Keď video necháš
bežať v tichu, appka prekladá aj hudbu a reklamy — vypnutie kanála 2 to zastaví.


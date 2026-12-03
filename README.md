# Live Voice Translator

Push-to-Talk hlasový prekladač pre Windows: podržíš **Space**, povieš vetu po slovensky,
po pustení sa nahrávka prepíše (Groq Whisper), preloží (DeepSeek) a prehrá vybraným
hlasom (Edge TTS) na zvolené výstupné zariadenie — slúchadlá alebo virtuálny kábel do Teams/Zoomu.

```
mikrofón → [PTT] → Groq Whisper (STT) → DeepSeek (preklad) → Edge TTS → výstupné zariadenie
```

## Čo to vie

| | |
|---|---|
| PTT | drž `Space` v okne alebo globálne (voliteľné), alebo tlačidlo MYSLI |
| Jazyky | zdroj sk / en / de / cs, cieľ podľa vybraného hlasu |
| Hlasy | 10 neurónových hlasov Edge TTS (SK, EN-US, EN-GB, DE, CZ) |
| Zariadenia | dynamický zoznam vstupov a výstupov, voľba sa pamätá medzi spusteniami |
| Bypass | prepne na púhy prechod zvuku bez prekladu („kill switch") |
| Náhľad | pri nahrávaní ukazuje úroveň a upozorní na ticho |
| Latencia | na tejto stanici: STT ~0,3 s, preklad ~0,6–1,0 s, TTS ~1,3 s |

## Spustenie

```bat
launch_gui.bat            :: GUI
run_cli.bat --list        :: zoznam audio zariadení
run_cli.bat --sec 4       :: CLI: Enter = nahrať 4 s, preložiť, prehrať
```

Priamo:

```bat
runtime\python.exe windows_gui.py
runtime\python.exe cli_translator.py --src sk --voice en-US-AriaNeural --sec 5
```

`runtime\` je priložený Python 3.14 s nainštalovanými knižnicami (PyQt6, sounddevice,
soundfile, edge-tts, keyboard). Ak ho nemáš, použi vlastný Python a `pip install -r requirements.txt`.

## Kľúče

V koreni projektu `.env` (nie je v gite):

```
GROQ_API_KEY=...        # Whisper STT (console.groq.com)
DEEPSEEK_API_KEY=...    # preklad (platform.deepseek.com)
```

## Overenie, že to naozaj funguje

```bat
runtime\python.exe selftest.py            :: celý reťazec bez mikrofónu a bez zvuku
runtime\python.exe selftest.py --play     :: navyše prehratie na výstup
runtime\python.exe tools\gui_smoke.py     :: postaví GUI, stlačí Space cez QTest, odfotí
```

`selftest.py` vyrobí slovenskú vetu cez Edge TTS, pustí ju cez STT → preklad → TTS
a vypíše, čo z toho vyšlo. Overuje teda všetky tri API a dekódovanie MP3 bez toho,
aby niekto musel hovoriť do mikrofónu.

## Štruktúra

```
windows_gui.py      PyQt6 okno, PTT, zariadenia, log
cli_translator.py   terminálová verzia s tým istým jadrom
core/
  settings.py       .env, translator_config.json, jazyky, hlasy
  devices.py        výpočet zariadení a ich stabilné hľadanie podľa názvu
  stt.py            Groq Whisper (WAV v pamäti, 16 kHz)
  translate.py      DeepSeek preklad
  tts.py            Edge TTS + prehratie s prevzorkovaním
  dsp.py            peak, FFT prevzorkovanie
  pipeline.py       poradie krokov a hlásenia o stave
selftest.py         end-to-end test bez mikrofónu
tools/gui_smoke.py  dymový test GUI
```

## Dva smery prekladu

Appka má dva režimy; prepínaš ich hore v okne.

| režim | kto hovorí | vstup | výstup | kde to počuješ |
|---|---|---|---|---|
| **PTT** (SK→EN) | ty | mikrofón headsetu | `CABLE Input` → Teams mikrofón | protistrana v hovore |
| **Počúvam hovor** (EN→SK) | protistrana | `CABLE Output` (alebo `Stereo Mix`) | slúchadlá | ty |

### Ako to zapojiť do Teams

**Smerom do hovoru (ty hovoríš po slovensky):**
1. Teams → Nastavenia → Zariadenia → **Mikrofón = `CABLE Output (VB-Audio Virtual Cable)`**
2. V appke režim PTT, výstup `CABLE Input`, drž Space a hovor.

**Smerom k tebe (protistrana hovorí po anglicky):**
1. Teams → Nastavenia → Zariadenia → **Reproduktor = `CABLE Input (VB-Audio Virtual Cable)`**
2. V appke režim *Počúvam hovor*, vstup `CABLE Output`, výstup slúchadlá → **Začať počúvať**.

> **Pozor na jednu vec:** VB-CABLE je jeden kábel, takže oba smery naraz nejdú —
> čo appka napíše do `CABLE Input`, to Teams číta z `CABLE Output`, a keby tam
> zároveň posielal aj Teams, zvuky sa zmiešajú. Pre súčasné obojsmerné použitie
> treba druhý kábel (VB-CABLE A+B alebo VoiceMeeter) alebo nechať protistranu
> hrať do slúchadiel a appku počúvať cez `Stereo Mix`.


## Dva paralelné prekladače (odporúčané zapojenie)

Obe vetvy bežia **súčasne**, netreba nič prepínať:

| vetva | vstup | výstup | kým to počuť |
|---|---|---|---|
| **Protistrana → ja** | `Speakers (Realtek) [Loopback]` | slúchadlá | ty (slovenský hlas) |
| **Ja → hovor** (PTT) | mikrofón headsetu | `CABLE Input` | protistrana v Teams |

V Teams na PC: **reproduktor = `Speakers (Realtek)`**, **mikrofón = `CABLE Output (VB-Audio)`**.

Zvuk hovoru sa berie cez **WASAPI loopback** (knižnica `soundcard`), takže druhý
virtuálny kábel netreba. Kábel `VB-CABLE` slúži len na cestu do hovoru.

**Prečo práve takto:** loopback číta to, čo zariadenie prehráva. Keď Teams hrá do
reproduktorov a slovenský preklad ide do slúchadiel, nič sa nenahráva dvakrát.
Keby oboje išlo do slúchadiel, appka na čas prehrávania ohluchne (spätná väzba).

Pozor: loopback zachytí **všetko**, čo PC prehráva (hudba, notifikácie). Ak chceš
izolovať len hovor, treba druhý kábel — VB-CABLE A+B (donateware, 15 $ + reboot).

## Obmedzenia, ktoré treba poznať

- **Smerovanie do Teams** vyžaduje nainštalovaný virtuálny audio kábel (napr. VB-CABLE):
  výstup nastav na `CABLE Input`, v Teams vyber `CABLE Output` ako mikrofón.
  Bez kábla appka prehráva len do slúchadiel/reproduktorov.
- **Bluetooth headset**: mikrofón sa prepne do HFP režimu (nižšia kvalita zvuku).
  Stream držíme otvorený, aby prvé slovo nevyšlo naprázdno — prvý pokus po
  pripojení preto môže trvať dlhšie.
- **Windows mikrofón**: ak je zariadenie stlmené alebo ho blokuje iná aplikácia,
  dostanete digitálne ticho; GUI ťa na to upozorní hláškou „Nahrávka je ticho".
- Preklad posiela text do cloudu (Groq + DeepSeek) — nie je to lokálne.

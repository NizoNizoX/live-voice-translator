import sys
import os
import subprocess

# 1. Clean up sys.path to exclude any Hermes Program Files paths
sys.path = [p for p in sys.path if "WindowsApps" not in p and "HermesAgent" not in p]

import json
import time
import queue
import threading
import sounddevice as sd
import keyboard
import requests
import tempfile
import asyncio
import edge_tts

# 2. Auto-load .env file from project root
env_path = os.path.join(os.path.dirname(__file__), ".env")
if os.path.exists(env_path):
    with open(env_path, "r", encoding="utf-8") as f:
        for line in f:
            if "=" in line and not line.startswith("#"):
                k, v = line.strip().split("=", 1)
                os.environ[k.strip()] = v.strip()

SAMPLE_RATE = 16000
channels = 1
audio_queue = queue.Queue()
is_recording = False
recording_chunks = []

def list_devices():
    print("\n--- DOSTUPNÉ AUDIO ZARIADENIA ---")
    devices = sd.query_devices()
    for i, dev in enumerate(devices):
        in_ch = dev['max_input_channels']
        out_ch = dev['max_output_channels']
        if in_ch > 0 or out_ch > 0:
            print(f"[{i}] {dev['name']} (In: {in_ch}, Out: {out_ch})")
    print("---------------------------------\n")

def audio_callback(indata, frames, time_info, status):
    if status:
        pass
    if is_recording:
        audio_queue.put(bytes(indata))

def translate_text(text: str) -> str:
    api_key = os.getenv("DEEPSEEK_API_KEY")
    if not api_key:
        return "[CHYBA: Chýba DEEPSEEK_API_KEY v prostredí]"
    
    url = "https://api.deepseek.com/v1/chat/completions"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}"
    }
    payload = {
        "model": "deepseek-chat",
        "messages": [
            {"role": "system", "content": "Translate the following Slovak text to English. Provide ONLY the translation."},
            {"role": "user", "content": text}
        ],
        "temperature": 0.3
    }
    try:
        res = requests.post(url, headers=headers, json=payload, timeout=5)
        if res.status_code == 200:
            return res.json()["choices"][0]["message"]["content"].strip()
        else:
            return f"[CHYBA API: {res.status_code} - {res.text}]"
    except Exception as e:
        return f"[VYNIMKA API: {e}]"

def transcribe_audio(audio_bytes: bytes) -> str:
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        return "[CHYBA: Chýba GROQ_API_KEY v prostredí]"
    
    url = "https://api.groq.com/openai/v1/audio/transcriptions"
    headers = {
        "Authorization": f"Bearer {api_key}"
    }
    
    temp_wav = tempfile.NamedTemporaryFile(delete=False, suffix=".wav")
    temp_wav.close()
    
    try:
        import wave
        import struct
        with wave.open(temp_wav.name, 'wb') as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(SAMPLE_RATE)
            
            num_samples = len(audio_bytes) // 4
            int16_data = bytearray()
            for i in range(num_samples):
                val = struct.unpack_from('f', audio_bytes, i * 4)[0]
                val = max(-1.0, min(1.0, val))
                int_val = int(val * 32767)
                int16_data.extend(struct.pack('h', int_val))
                
            wf.writeframes(int16_data)
            
        with open(temp_wav.name, 'rb') as f:
            files = {"file": ("audio.wav", f, "audio/wav")}
            data = {
                "model": "whisper-large-v3-turbo",
                "language": "sk",
                "response_format": "text"
            }
            res = requests.post(url, headers=headers, files=files, data=data, timeout=10)
            if res.status_code == 200:
                return res.text.strip()
            else:
                return f"[CHYBA GROQ STT: {res.status_code} - {res.text}]"
    except Exception as e:
        return f"[VYNIMKA STT: {e}]"
    finally:
        if os.path.exists(temp_wav.name):
            try:
                os.remove(temp_wav.name)
            except:
                pass

async def generate_tts(text: str, output_path: str, voice: str = "en-US-GuyNeural"):
    communicate = edge_tts.Communicate(text, voice)
    await communicate.save(output_path)

def play_audio_file(file_path: str, out_idx: int):
    print(f"[INFO] Prehrávam audio cez výstupné zariadenie ID {out_idx}...")
    try:
        ps_command = "Add-Type -AssemblyName presentationCore; $mediaPlayer = New-Object system.windows.media.mediaplayer; $mediaPlayer.open('" + file_path + "'); $mediaPlayer.Play(); Start-Sleep -Seconds 4"
        subprocess.run(["powershell", "-Command", ps_command], capture_output=True)
        print("[INFO] Prehrávanie dokončené.")
    except Exception as e:
        print(f"[CHYBA PREHRÁVANIA] {e}]")

def process_recorded_audio(chunks_list, mic_idx, out_idx, selected_voice):
    if not chunks_list:
        print("[INFO] Žiadne audio dáta.")
        return
    
    audio_bytes = b"".join(chunks_list)
    total_bytes = len(audio_bytes)
    duration = total_bytes / (SAMPLE_RATE * 4)
    print(f"\n[INFO] Zaznamenané {duration:.2f} sekúnd zvuku. Transkribujem cez Groq Whisper...")

    sk_text = transcribe_audio(audio_bytes)
    print(f"[SK]: {sk_text}")
    
    if not sk_text or "CHYBA" in sk_text or len(sk_text) < 2:
        print("[INFO] Žiadny zmysluplný text nebol rozpoznaný.")
        return

    print("[INFO] Prekladám cez DeepSeek API...")
    translation = translate_text(sk_text)
    print(f"[EN]: {translation}")
    
    print("[INFO] Generujem hlas (Edge TTS)...")
    temp_mp3 = tempfile.NamedTemporaryFile(delete=False, suffix=".mp3")
    temp_mp3.close()
    
    try:
        asyncio.run(generate_tts(translation, temp_mp3.name, selected_voice))
        play_audio_file(temp_mp3.name, out_idx)
    finally:
        if os.path.exists(temp_mp3.name):
            try:
                os.remove(temp_mp3.name)
            except:
                pass
    print("[INFO] Pripravené na ďalší vstup.\n")

def main():
    print("=== LIVE VOICE TRANSLATOR (CLI PTT + GROQ STT + DEEPSEEK + TTS) ===")
    list_files = True
    list_devices()

    SETTINGS_FILE = "device_settings.json"
    saved_mic, saved_out = 7, 4
    if os.path.exists(SETTINGS_FILE):
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                saved_mic = data.get("mic_idx", 7)
                saved_out = data.get("out_idx", 4)
                saved_voice = data.get("voice", "en-US-GuyNeural")
                saved_out = data.get("out_idx", 4)
        except:
            pass

    voices = {
        "1": ("en-US-GuyNeural", "Mužský (Guy - prirodzený)"),
        "2": ("en-US-ChristopherNeural", "Mužský (Christopher - hlboký/profesionálny)"),
        "3": ("en-US-AriaNeural", "Ženský (Aria - prirodzený)"),
        "4": ("en-US-JennyNeural", "Ženský (Jenny - teplý)")
    }
    
    # Find default choice number based on saved voice
    default_choice_key = "1"
    saved_voice = "en-US-GuyNeural"
    if os.path.exists(SETTINGS_FILE):
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                saved_voice = data.get("voice", "en-US-GuyNeural")
                for k, v in voices.items():
                    if v[0] == saved_voice:
                        default_choice_key = k
        except:
            pass

    print("
Dostupné hlasy pre anglický výstup:")
    for k, v in voices.items():
        print(f"[{k}] {v[1]}")
    
    voice_input = input(f"Vyber hlas (1-4) [{default_choice_key} - {saved_voice}]: ").strip()
    if voice_input in voices:
        selected_voice = voices[voice_input][0]
    else:
        selected_voice = saved_voice

    try:
        mic_input = input(f"Zadaj číslo mikrofónu (vstup) [{saved_mic}]: ").strip()
        mic_idx = int(mic_input) if mic_input else saved_mic

        out_input = input(f"Zadaj číslo reproduktora/slúchadiel (výstup) [{saved_out}]: ").strip()
        out_idx = int(out_input) if out_input else saved_out
        
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump({"mic_idx": mic_idx, "out_idx": out_idx, "voice": selected_voice}, f)
    except ValueError:
        print("Neplatný vstup, končím.")
        return

    print(f"\n[INFO] Nastavené: Mic ID {mic_idx}, Out ID {out_idx}")
    print("[INFO] Aplikácia beží. DRŽ [SPACEBAR] pre nahrávanie, PUSTI pre preklad.")
    print("[INFO] Pre ukončenie stlač [ESC].\n")

    global is_recording, recording_chunks

    def on_press(e):
        global is_recording, recording_chunks
        if not is_recording:
            is_recording = True
            recording_chunks = []
            print("\r[🔴 NAHRÁVAM... Hovorte po slovensky]", end="", flush=True)

    def on_release(e):
        global is_recording, recording_chunks
        if is_recording:
            is_recording = False
            print("\r[⏳ SPRACOVÁVAM...]                      ")
            threading.Thread(target=process_recorded_audio, args=(list(recording_chunks), mic_idx, out_idx, selected_voice)).start()

    keyboard.on_press_key('space', on_press, suppress=False)
    keyboard.on_release_key('space', on_release)

    try:
        with sd.InputStream(device=mic_idx, channels=channels, samplerate=SAMPLE_RATE, dtype='float32', callback=audio_callback):
            while True:
                while not audio_queue.empty():
                    recording_chunks.append(audio_queue.get_nowait())
                time.sleep(0.01)
                if keyboard.is_pressed('esc'):
                    break
    except KeyboardInterrupt:
        pass
    print("\n[INFO] Aplikácia ukončená.")

if __name__ == "__main__":
    main()

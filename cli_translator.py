import os
import sys
import time
import queue
import threading
import sounddevice as sd
import numpy as np
import keyboard
import requests
import tempfile
import asyncio
import edge_tts

# Configuration & State
SAMPLE_RATE = 16000
channels = 1
audio_queue = queue.Queue()
is_recording = False
recording_data = []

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
        print(f"[AUDIO STATUS] {status}", flush=True)
    if is_recording:
        audio_data = indata.copy()
        audio_queue.put(audio_data)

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

async def speak_text(text: str):
    communicate = edge_tts.Communicate(text, "en-US-AriaNeural")
    with tempfile.NamedTemporaryFile(delete=False, suffix=".mp3") as tf:
        temp_name = tf.name
    try:
        await communicate.save(temp_name)
        # Note: Playing audio back can be done via sounddevice or system player
        print(f"[TTS] Vygenerované audio do {temp_name}")
    except Exception as e:
        print(f"[TTS CHYBA] {e}")

def process_recorded_audio(data_list, mic_idx, out_idx):
    if not data_list:
        print("[INFO] Žiadne audio dáta na spracovanie.")
        return
    
    audio_np = np.concatenate(data_list, axis=0)
    duration = len(audio_np) / SAMPLE_RATE
    print(f"\n[INFO] Nahratých {duration:.2f} sekúnd audia.")

    # SIMULATION / MOCK STT FOR NOW (Since local whisper requires heavy torch/ C++ setup, 
    # but we can allow text input testing or integrate actual STT).
    # Let's prompt user or simulate transcription if audio is present.
    # For a real test, let's allow typing or plug in Groq/Whisper if available.
    
    # For now, let's do a test translation of a sample Slovak sentence to prove the API works,
    # and explain how to hook up STT.
    sample_sk = "Dobrý deň, chcel by som sa opýtať na termín dodania."
    print(f"[SK (Simulovaný prepis z mic)]: {sample_sk}")
    
    print("[INFO] Prekladám cez DeepSeek...")
    translation = translate_text(sample_sk)
    print(f"[EN (Preklad)]: {translation}")
    
    print("[INFO] Generujem hlas cez Edge TTS...")
    asyncio.run(speak_text(translation))
    print("[INFO] Hotovo. Pripravené na ďalší vstup.\n")

def main():
    print("=== LIVE VOICE TRANSLATOR (CLI PTT MODE) ===")
    list_devices()

    try:
        mic_idx = int(input("Zadaj číslo mikrofónu (vstup): "))
        out_idx = int(input("Zadaj číslo reproduktora/slúchadiel (výstup): "))
    except ValueError:
        print("Neplatný vstup, končím.")
        return

    print(f"\n[INFO] Nastavené: Mic ID {mic_idx}, Out ID {out_idx}")
    print("[INFO] Aplikácia beží. DRŽ [SPACEBAR] pre nahrávanie, PUSTI pre preklad.")
    print("[INFO] Pre ukončenie stlač [ESC] alebo [Ctrl+C].\n")

    global is_recording, recording_data

    def on_press(e):
        global is_recording, recording_data
        if not is_recording:
            is_recording = True
            recording_data = []
            print("\r[🔴 NAHRÁVAM... Hovorte po slovensky]", end="", flush=True)

    def on_release(e):
        global is_recording, recording_data
        if is_recording:
            is_recording = False
            print("\r[⏳ SPRACOVÁVAM...]                      ")
            # Process in background thread to not block keyboard hook
            threading.Thread(target=process_recorded_audio, args=(list(recording_data), mic_idx, out_idx)).start()

    keyboard.on_press_key('space', on_press, suppress=False)
    keyboard.on_release_key('space', on_release)

    # Start audio stream in background
    try:
        with sd.InputStream(device=mic_idx, channels=channels, samplerate=SAMPLE_RATE, callback=audio_callback):
            while True:
                if is_recording and not audio_queue.empty():
                    while not audio_queue.empty():
                        recording_data.append(audio_queue.get_nowait())
                time.sleep(0.01)
                if keyboard.is_pressed('esc'):
                    break
    except KeyboardInterrupt:
        pass
    print("\n[INFO] Aplikácia ukončená.")

if __name__ == "__main__":
    main()

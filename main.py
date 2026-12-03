import sys
import os
import yaml
import sounddevice as sd
from PyQt6.QtWidgets import QApplication

# Ensure modules in path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from core.audio_manager import AudioManager
from core.pipeline import TranslationPipeline
from modules.translator import DeepSeekTranslator
from modules.tts import EdgeTTSEngine
from ui.overlay import SubtitleOverlay

def load_config():
    config_path = "config.yaml"
    if os.path.exists(config_path):
        with open(config_path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f)
    return {}

def list_audio_devices():
    print("=== Available Audio Devices ===")
    print(sd.query_devices())
    print("===============================")

if __name__ == "__main__":
    print("Starting Live Voice Translator...")
    config = load_config()
    
    # List audio devices for debugging/setup
    list_audio_devices()

    # Check DeepSeek API Key
    api_key = os.getenv("DEEPSEEK_API_KEY")
    if not api_key:
        print("[WARNING] DEEPSEEK_API_KEY environment variable is not set! Translation will fail until set.")

    app = QApplication(sys.argv)
    
    # Initialize components
    audio_cfg = config.get("audio", {})
    audio_mgr = AudioManager(
        input_device=audio_cfg.get("input_device"),
        output_device=audio_cfg.get("output_device"),
        sample_rate=audio_cfg.get("sample_rate", 16000)
    )
    
    translator = DeepSeekTranslator(api_key=api_key)
    tts = EdgeTTSEngine()
    
    # UI Overlay
    overlay = SubtitleOverlay()

    # Wire up buttons
    def on_bypass_toggle(checked):
        pipeline.set_bypass(checked)
        overlay.bypass_btn.setText(f"Bypass: {'ON' if checked else 'OFF'}")

    overlay.bypass_btn.toggled.connect(on_bypass_toggle)

    # Pipeline
    pipeline = TranslationPipeline(
        audio_manager=audio_mgr,
        translator=translator,
        tts_engine=tts,
        ui_callback=lambda type, text: overlay.update_subtitle(text)
    )

    # Start services
    # audio_mgr.start()
    # pipeline.start()

    overlay.show()
    print("Application UI loaded. Close window to exit.")
    sys.exit(app.exec())

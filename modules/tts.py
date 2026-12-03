import asyncio
import edge_tts
import os
import logging
import tempfile

class EdgeTTSEngine:
    def __init__(self, voice="en-US-AriaNeural"):
        self.voice = voice

    async def _generate_audio_file(self, text: str, output_path: str):
        communicate = edge_tts.Communicate(text, self.voice)
        await communicate.save(output_path)

    def synthesize_to_file(self, text: str) -> str:
        """Generates MP3/WAV audio file from text synchronously."""
        temp_file = tempfile.NamedTemporaryFile(delete=False, suffix=".mp3")
        temp_file.close()
        
        try:
            asyncio.run(self._generate_audio_file(text, temp_file.name))
            return temp_file.name
        except Exception as e:
            logging.error(f"TTS synthesis error: {e}")
            if os.path.exists(temp_file.name):
                os.remove(temp_file.name)
            return None

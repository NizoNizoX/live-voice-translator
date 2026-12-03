import sounddevice as sd
import numpy as np
import queue
import logging

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

class AudioManager:
    def __init__(self, input_device=None, output_device=None, sample_rate=16000):
        self.sample_rate = sample_rate
        self.input_queue = queue.Queue()
        self.output_queue = queue.Queue()
        
        self.in_idx = self._resolve_device(input_device, 'input')
        self.out_idx = self._resolve_device(output_device, 'output')
        logging.info(f"Audio Input Device ID: {self.in_idx}, Output Device ID: {self.out_idx}")

    def _resolve_device(self, name, kind):
        if name is None:
            return None
        devices = sd.query_devices()
        for idx, dev in enumerate(devices):
            if name.lower() in dev['name'].lower() and dev[kind+'_channels'] > 0:
                return idx
        logging.warning(f"Device '{name}' ({kind}) not found. Using default.")
        return None

    def callback(self, indata, outdata, frames, time_info, status):
        if status:
            logging.warning(f"Audio status: {status}")
        # Push captured audio to processing queue
        self.input_queue.put(indata.copy())
        
        try:
            # Pop synthesized/bypassed audio to playback
            data = self.output_queue.get_nowait()
            outdata[:] = data
        except queue.Empty:
            outdata.fill(0)

    def start(self):
        self.stream = sd.Stream(
            device=(self.in_idx, self.out_idx),
            samplerate=self.sample_rate,
            channels=1,
            dtype='float32',
            callback=self.callback
        )
        self.stream.start()
        logging.info("Audio stream started.")

    def stop(self):
        if hasattr(self, 'stream') and self.stream.active:
            self.stream.stop()
            self.stream.close()
            logging.info("Audio stream stopped.")

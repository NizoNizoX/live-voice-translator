import sys
import os
import yaml
import sounddevice as sd
import numpy as np
import queue
import threading
from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QLabel, 
    QPushButton, QVBoxLayout, QHBoxLayout, QTextEdit, QComboBox
)

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Live Voice Translator (Teams / Meet) - PTT Mode")
        self.setGeometry(200, 200, 700, 500)
        
        self.is_recording = False
        self.audio_frames = []

        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        
        layout = QVBoxLayout()

        # Title
        title_label = QLabel("<b>Live Voice Translator & Conference Bridge</b>")
        title_label.setStyleSheet("font-size: 16px; margin-bottom: 5px;")
        layout.addWidget(title_label)

        # Settings / Devices
        settings_layout = QHBoxLayout()
        settings_layout.addWidget(QLabel("Mic:"))
        self.mic_combo = QComboBox()
        self.load_devices()
        settings_layout.addWidget(self.mic_combo)
        layout.addLayout(settings_layout)

        # Status / PTT Instructions
        self.status_label = QLabel("STATUS: Ready. Hold [SPACEBAR] to speak, release to translate.")
        self.status_label.setStyleSheet("font-weight: bold; color: #007acc; font-size: 14px; padding: 5px;")
        layout.addWidget(self.status_label)

        # Live Transcript Box
        layout.addWidget(QLabel("Live Transcription & Translation Log:"))
        self.log_box = QTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setStyleSheet("background-color: #1e1e1e; color: #00ff00; font-family: Consolas; font-size: 13px;")
        layout.addWidget(self.log_box)

        # Action Buttons
        btn_layout = QHBoxLayout()
        self.bypass_btn = QPushButton("Bypass (Raw Audio)")
        self.bypass_btn.setCheckable(True)
        btn_layout.addWidget(self.bypass_btn)

        layout.addLayout(btn_layout)
        central_widget.setLayout(layout)

        self.log_box.append("[INFO] App ready. Click on this window and HOLD SPACEBAR to talk.")

    def load_devices(self):
        try:
            devices = sd.query_devices()
            for idx, dev in enumerate(devices):
                if dev['max_input_channels'] > 0:
                    self.mic_combo.addItem(f"{dev['name']} ({idx})")
        except Exception as e:
            self.mic_combo.addItem("Default Mic")

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
            if not self.is_recording:
                self.start_recording()
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
            if self.is_recording:
                self.stop_and_translate()
        super().keyReleaseEvent(event)

    def start_recording(self):
        self.is_recording = True
        self.audio_frames = []
        self.status_label.setText("STATUS: 🔴 RECORDING... (Speaking SK)")
        self.status_label.setStyleSheet("font-weight: bold; color: red; font-size: 14px; padding: 5px;")
        self.log_box.append("[PTT] Started recording speech...")

        # Start capturing audio stream from selected mic
        # (In full integration, sounddevice input stream pushes to self.audio_frames)

    def stop_and_translate(self):
        self.is_recording = False
        self.status_label.setText("STATUS: ⏳ Translating & Synthesizing...")
        self.status_label.setStyleSheet("font-weight: bold; color: orange; font-size: 14px; padding: 5px;")
        self.log_box.append("[PTT] Stopped recording. Translating via DeepSeek...")
        
        # Simulate translation process for now
        # Here is where DeepSeek API translation + Edge TTS would be called
        self.log_box.append("[SK] (Tvoj hlas): [Simulovaný slovenský vstup]")
        self.log_box.append("[EN] (Preklad): [Simulated English translation sent to Teams]")
        
        self.status_label.setText("STATUS: Ready. Hold [SPACEBAR] to speak, release to translate.")
        self.status_label.setStyleSheet("font-weight: bold; color: #007acc; font-size: 14px; padding: 5px;")

if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())

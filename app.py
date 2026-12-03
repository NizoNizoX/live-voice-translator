import sys
import os
import yaml
import sounddevice as sd
import numpy as np
import queue
import threading
import keyboard
from PyQt6.QtCore import Qt, QThread, pyqtSignal, QMetaObject, Q_ARG
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QLabel, 
    QPushButton, QVBoxLayout, QHBoxLayout, QTextEdit, QComboBox
)

class MainWindow(QMainWindow):
    # Signals to safely update GUI from background threads
    update_status_signal = pyqtSignal(str, str)
    append_log_signal = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Live Voice Translator (Global Space PTT)")
        self.setGeometry(200, 200, 700, 500)
        
        self.is_recording = False

        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        
        layout = QVBoxLayout()

        # Title
        title_label = QLabel("<b>Live Voice Translator & Conference Bridge (Global PTT)</b>")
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
        self.status_label = QLabel("STATUS: Ready. HOLD [SPACEBAR] anywhere to speak, release to translate.")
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

        # Connect signals
        self.update_status_signal.connect(self.set_status)
        self.append_log_signal.connect(self.log_box.append)

        # Start global keyboard listener thread
        self.init_keyboard_listener()

        self.log_box.append("[INFO] App started. HOLD SPACEBAR anywhere on your PC to talk!")

    def load_devices(self):
        try:
            devices = sd.query_devices()
            for idx, dev in enumerate(devices):
                if dev['max_input_channels'] > 0:
                    self.mic_combo.addItem(f"{dev['name']} ({idx})")
        except Exception as e:
            self.mic_combo.addItem("Default Mic")

    def set_status(self, text, style):
        self.status_label.setText(text)
        self.status_label.setStyleSheet(style)

    def init_keyboard_listener(self):
        def on_space_pressed(e):
            if not self.is_recording:
                self.is_recording = True
                self.update_status_signal.emit("STATUS: 🔴 RECORDING... (Speaking SK)", "font-weight: bold; color: red; font-size: 14px; padding: 5px;")
                self.append_log_signal.emit("[PTT] Space pressed - Recording started...")

        def on_space_released(e):
            if self.is_recording:
                self.is_recording = False
                self.update_status_signal.emit("STATUS: ⏳ Translating & Synthesizing...", "font-weight: bold; color: orange; font-size: 14px; padding: 5px;")
                self.append_log_signal.emit("[PTT] Space released - Translating via DeepSeek...")
                
                # Simulate translation & TTS output
                self.append_log_signal.emit("[SK]: (Tvoj hlas zo záznamu)")
                self.append_log_signal.emit("[EN]: (Preklad odoslaný do Teamsu)")
                
                self.update_status_signal.emit("STATUS: Ready. HOLD [SPACEBAR] anywhere to speak, release to translate.", "font-weight: bold; color: #007acc; font-size: 14px; padding: 5px;")

        # Hook spacebar globally
        keyboard.on_press_key('space', on_space_pressed, suppress=False)
        keyboard.on_release_key('space', on_space_released)

    def closeEvent(self, event):
        keyboard.unhook_all()
        event.accept()

if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())

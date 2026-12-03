import sys
import os
import yaml
import sounddevice as sd
from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QLabel, 
    QPushButton, QVBoxLayout, QHBoxLayout, QTextEdit, QComboBox, QCheckBox
)

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Live Voice Translator (Teams / Meet)")
        self.setGeometry(200, 200, 650, 500)
        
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

        # Mode selection
        mode_layout = QHBoxLayout()
        self.ptt_checkbox = QPushButton("Push-to-Talk (Hold)")
        self.ptt_checkbox.setCheckable(True)
        mode_layout.addWidget(self.ptt_checkbox)

        self.bypass_checkbox = QPushButton("Bypass (Raw Audio)")
        self.bypass_checkbox.setCheckable(True)
        mode_layout.addWidget(self.bypass_checkbox)
        layout.addLayout(mode_layout)

        # Live Transcript Box
        layout.addWidget(QLabel("Live Transcription & Translation Log:"))
        self.log_box = QTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setStyleSheet("background-color: #1e1e1e; color: #00ff00; font-family: Consolas; font-size: 13px;")
        layout.addWidget(self.log_box)

        # Action Buttons
        btn_layout = QHBoxLayout()
        self.start_btn = QPushButton("Start Translation")
        self.start_btn.setStyleSheet("background-color: #28a745; color: white; font-weight: bold; padding: 8px;")
        self.start_btn.clicked.connect(self.start_translation)
        btn_layout.addWidget(self.start_btn)

        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setStyleSheet("background-color: #dc3545; color: white; font-weight: bold; padding: 8px;")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stop_translation)
        btn_layout.addWidget(self.stop_btn)

        layout.addLayout(btn_layout)
        central_widget.setLayout(layout)

    def load_devices(self):
        try:
            devices = sd.query_devices()
            for idx, dev in enumerate(devices):
                if dev['max_input_channels'] > 0:
                    self.mic_combo.addItem(f"{dev['name']} ({idx})")
        except Exception as e:
            self.mic_combo.addItem("Default Mic")

    def start_translation(self):
        self.log_box.append("[INFO] Translation bridge started (Simulated / Ready for audio stream).")
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)

    def stop_translation(self):
        self.log_box.append("[INFO] Translation bridge stopped.")
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)

if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())

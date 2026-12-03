import sys
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget, QPushButton, QHBoxLayout

class SubtitleOverlay(QWidget):
    def __init__(self):
        super().__init__()
        self.init_ui()

    def init_ui(self):
        # Always on top, frameless, transparent window for live subtitles
        self.setWindowFlags(
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setGeometry(100, 100, 800, 150)

        layout = QVBoxLayout()

        # Subtitle label
        self.subtitle_label = QLabel("Live Translation Subtitles...", self)
        self.subtitle_label.setStyleSheet(
            "color: yellow; font-size: 20px; font-weight: bold; background-color: rgba(0, 0, 0, 150); padding: 10px; border-radius: 8px;"
        )
        self.subtitle_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.subtitle_label)

        # Control panel layout (Bypass & PTT buttons)
        controls_layout = QHBoxLayout()
        
        self.bypass_btn = QPushButton("Bypass: OFF")
        self.bypass_btn.setCheckable(True)
        controls_layout.addWidget(self.bypass_btn)

        self.ptt_btn = QPushButton("Push-to-Talk (Hold)")
        controls_layout.addWidget(self.ptt_btn)

        layout.addLayout(controls_layout)
        self.setLayout(layout)

    def update_subtitle(self, text: str):
        self.subtitle_label.setText(text)

if __name__ == "__main__":
    app = QApplication(sys.argv)
    overlay = SubtitleOverlay()
    overlay.show()
    sys.exit(app.exec())

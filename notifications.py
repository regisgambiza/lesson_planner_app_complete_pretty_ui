from enum import Enum
from PyQt5.QtWidgets import QLabel
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QColor

class JobStatus(Enum):
    PENDING = "Pending"
    IN_PROGRESS = "In Progress"
    COMPLETED = "Completed"
    FAILED = "Failed"
    
    @property
    def color(self):
        colors = {
            JobStatus.PENDING: QColor(128, 128, 128),  # Gray
            JobStatus.IN_PROGRESS: QColor(0, 123, 255),  # Blue
            JobStatus.COMPLETED: QColor(40, 167, 69),    # Green
            JobStatus.FAILED: QColor(220, 53, 69)        # Red
        }
        return colors[self]

class Toast(QLabel):
    def __init__(self, parent=None, duration=3000):
        super().__init__(parent)
        self.duration = duration
        self.setAlignment(Qt.AlignCenter)
        self.setStyleSheet("""
            QLabel {
                color: white;
                padding: 10px 20px;
                border-radius: 5px;
                background-color: rgba(0, 0, 0, 0.8);
            }
        """)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.hide()

    def showMessage(self, message, status=None):
        self.setText(message)
        if status:
            color = status.color
            self.setStyleSheet(f"""
                QLabel {{
                    color: white;
                    padding: 10px 20px;
                    border-radius: 5px;
                    background-color: rgba({color.red()}, {color.green()}, {color.blue()}, 0.9);
                }}
            """)
        
        # Position at bottom center of parent
        parent_rect = self.parent().rect()
        self.adjustSize()
        x = (parent_rect.width() - self.width()) // 2
        y = parent_rect.height() - self.height() - 20
        self.move(x, y)
        
        self.show()
        QTimer.singleShot(self.duration, self.hide)
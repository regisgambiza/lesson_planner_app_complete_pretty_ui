from PyQt5.QtWidgets import QWidget, QHBoxLayout, QLabel, QProgressBar
from PyQt5.QtCore import Qt
from notifications import JobStatus

class QueueItem(QWidget):
    def __init__(self, job, parent=None):
        super().__init__(parent)
        self.job = job
        self.status = JobStatus.PENDING
        
        layout = QHBoxLayout()
        layout.setContentsMargins(5, 5, 5, 5)
        
        # Job description
        desc = f"{job['grade']} Term {job['term']} ({job['weeks']} weeks)"
        self.label = QLabel(desc)
        layout.addWidget(self.label)
        
        # Status indicator
        self.status_label = QLabel(self.status.value)
        self.status_label.setStyleSheet(f"color: {self.status.color.name()}")
        layout.addWidget(self.status_label)
        
        # Progress bar
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setFixedWidth(100)
        layout.addWidget(self.progress)
        
        self.setLayout(layout)
    
    def update_status(self, status, progress=None):
        self.status = status
        self.status_label.setText(status.value)
        self.status_label.setStyleSheet(f"color: {status.color.name()}")
        if progress is not None:
            self.progress.setValue(progress)
            
    def get_description(self):
        return self.label.text()
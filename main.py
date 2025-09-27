import sys
from PyQt5 import QtWidgets
from gui import LessonPlannerApp

if __name__ == "__main__":
    app = QtWidgets.QApplication(sys.argv)
    window = LessonPlannerApp()
    window.show()
    sys.exit(app.exec_())
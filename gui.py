import logging
import os
import json
import re
from PyQt5 import QtWidgets, uic
from PyQt5.QtWidgets import QMessageBox, QTreeWidgetItem
from planner import LessonPlanner, load_config
from auth import google_login
from gdocs import duplicate_template, replace_placeholders

# Configure logging
logging.basicConfig(
    level=logging.DEBUG,
    format='%(asctime)s - %(levelname)s - %(module)s - %(message)s',
    handlers=[
        logging.FileHandler('lesson_planner.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

def load_topics(filename="topics.json"):
    logger.debug(f"Attempting to load topics from {filename}")
    try:
        if not os.path.exists(filename):
            logger.error(f"Topics file {filename} not found")
            raise FileNotFoundError(f"{filename} not found")
        with open(filename, "r", encoding="utf-8") as f:
            topics = json.load(f)
            logger.info(f"Successfully loaded topics from {filename}")
            return topics
    except Exception as e:
        logger.error(f"Error loading topics: {e}")
        return {}

class LessonPlannerApp(QtWidgets.QMainWindow):
    import logging
import os
import json
import re
from PyQt5 import QtWidgets, uic
from PyQt5.QtWidgets import QMessageBox, QTreeWidgetItem
from planner import LessonPlanner, load_config
from auth import google_login
from gdocs import duplicate_template, replace_placeholders

# Configure logging
logging.basicConfig(
    level=logging.DEBUG,
    format='%(asctime)s - %(levelname)s - %(module)s - %(message)s',
    handlers=[
        logging.FileHandler('lesson_planner.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

def load_topics(filename="topics.json"):
    logger.debug(f"Attempting to load topics from {filename}")
    try:
        if not os.path.exists(filename):
            logger.error(f"Topics file {filename} not found")
            raise FileNotFoundError(f"{filename} not found")
        with open(filename, "r", encoding="utf-8") as f:
            topics = json.load(f)
            logger.info(f"Successfully loaded topics from {filename}")
            return topics
    except Exception as e:
        logger.error(f"Error loading topics: {e}")
        return {}

class LessonPlannerApp(QtWidgets.QMainWindow):
    TEMPLATE_DOC_ID = "12e6qwrMHyWA0wE_xoC_TbP_s0GisJ5Ta9Zi9sh7bf64"

    def __init__(self):
        super().__init__()
        logger.debug("Initializing LessonPlannerApp")
        try:
            uic.loadUi("gui.ui", self)
            logger.info("Loaded GUI from gui.ui")
            topics = load_topics()
            self.populate_topics_tree(topics)
            self.generateButton.clicked.connect(self.generate_plan)
            self.uploadButton.clicked.connect(self.upload_flow)
            self.latest_replacements = None
            self.latest_doc_preview = None
            logger.info("LessonPlannerApp initialization complete")
        except Exception as e:
            logger.error(f"Failed to initialize LessonPlannerApp: {e}")
            QMessageBox.critical(self, "Initialization Error", f"Failed to initialize: {e}")

    def populate_topics_tree(self, topics):
        logger.debug("Populating topic tree")
        self.topicTree.clear()
        try:
            for grade, chapters in topics.items():
                grade_item = QTreeWidgetItem([grade])
                self.topicTree.addTopLevelItem(grade_item)
                for chapter, details in chapters.items():
                    chapter_item = QTreeWidgetItem([chapter])
                    grade_item.addChild(chapter_item)
                    for subtopic in details.get("subtopics", []):
                        sub_item = QTreeWidgetItem([subtopic])
                        sub_item.setCheckState(0, 0)
                        chapter_item.addChild(sub_item)
            logger.info("Topic tree populated successfully")
        except Exception as e:
            logger.error(f"Error populating topic tree: {e}")

    def get_selected_subtopics(self):
        logger.debug("Retrieving selected subtopics")
        selected = []
        grade = None
        main_topic = None
        try:
            root = self.topicTree.invisibleRootItem()
            for i in range(root.childCount()):
                grade_item = root.child(i)
                if not grade:
                    grade = grade_item.text(0)
                for j in range(grade_item.childCount()):
                    chapter_item = grade_item.child(j)
                    if not main_topic:
                        main_topic = chapter_item.text(0)
                    for k in range(chapter_item.childCount()):
                        sub_item = chapter_item.child(k)
                        if sub_item.checkState(0):
                            selected.append(sub_item.text(0))
            logger.info(f"Selected subtopics: {selected}, Grade: {grade}, Main Topic: {main_topic}")
            return selected, grade, main_topic
        except Exception as e:
            logger.error(f"Error retrieving selected subtopics: {e}")
            return [], None, None

    def generate_plan(self):
        logger.debug("Starting lesson plan generation")
        self.statusbar.showMessage("Generating lesson plan...", 5000)
        week = self.weekInput.text().strip()
        term = self.termInput.text().strip()
        try:
            num_days = int(self.daysInput.text()) if self.daysInput.text().strip() else 4
            if num_days < 1:
                raise ValueError("Number of days must be positive")
        except ValueError as e:
            logger.warning(f"Invalid number of days input, using default (4): {e}")
            self.statusbar.showMessage("Invalid number of days, using default (4)", 5000)
            num_days = 4
        subtopics, grade, main_topic = self.get_selected_subtopics()
        if not all([week, term, subtopics, grade, main_topic]):
            logger.warning("Missing required inputs for plan generation")
            QMessageBox.warning(self, "Input Error", "Please fill all fields and select at least one subtopic.")
            return
        try:
            config = load_config()
            model = config.get("ollama_model", "Lazysniper/HorizaEdu:latest")
            logger.debug(f"Using model {model} for lesson plan generation")
            planner = LessonPlanner(model_name=model)
            output_text, replacements = planner.create_plan(grade, week, term, main_topic, subtopics, num_days)
            self.outputText.setPlainText(output_text)
            self.latest_replacements = replacements
            self.latest_doc_preview = output_text
            logger.info(f"Lesson plan generated with replacements: {list(replacements.keys())}")
            self.statusbar.showMessage("Lesson plan generated. Ready to upload.", 5000)
            QMessageBox.information(self, "Generated", "Lesson plan generated and previewed below. Use 'Upload to Google Docs' to create a doc from template and insert content.")
        except Exception as e:
            logger.error(f"Error generating lesson plan: {e}")
            self.statusbar.showMessage("Plan generation failed!", 5000)
            QMessageBox.critical(self, "Generation Failed", f"An error occurred: {e}")

    def upload_flow(self):
        logger.debug("Starting upload flow")
        if not self.latest_replacements:
            logger.warning("No lesson plan available for upload")
            QMessageBox.warning(self, "No Plan", "Generate a lesson plan first.")
            return
        resp = QMessageBox.question(self, "Upload", "Upload the preview to Google Docs?", QMessageBox.Yes | QMessageBox.No)
        if resp != QMessageBox.Yes:
            logger.info("Upload cancelled by user")
            return
        self.statusbar.showMessage("Uploading to Google Docs...", 5000)
        try:
            # Extract numeric parts for file name
            week = self.weekInput.text().strip()
            term = self.termInput.text().strip()
            _, grade, _ = self.get_selected_subtopics()
            grade_num = re.search(r'\d+', grade) if grade else None
            term_num = re.search(r'\d+', term) if term else None
            week_num = re.search(r'\d+', week) if week else None
            grade_num = grade_num.group(0) if grade_num else "Unknown"
            term_num = term_num.group(0) if term_num else "Unknown"
            week_num = week_num.group(0) if week_num else "Unknown"
            new_name = f"Lesson Plan 2025-26 G.{grade_num} MATH - T{term_num} W{week_num}"
            logger.debug(f"Constructed file name: {new_name}")
            
            creds = google_login()
            logger.debug("Google authentication successful")
            new_doc_id = duplicate_template(creds, self.TEMPLATE_DOC_ID, new_name)
            logger.debug(f"Duplicated template, new doc ID: {new_doc_id}")
            replace_placeholders(creds, new_doc_id, self.latest_replacements)
            logger.debug("Placeholders replaced successfully")
            url = f"https://docs.google.com/document/d/{new_doc_id}/edit"
            self.statusbar.showMessage("Upload successful!", 5000)
            QMessageBox.information(self, "Done", f"Uploaded to Google Docs:\n{url}")
            logger.info(f"Upload successful, document URL: {url}")
        except Exception as e:
            logger.error(f"Upload failed: {e}")
            self.statusbar.showMessage("Upload failed!", 5000)
            QMessageBox.critical(self, "Upload Failed", f"An error occurred: {e}")

    def __init__(self):
        super().__init__()
        logger.debug("Initializing LessonPlannerApp")
        try:
            uic.loadUi("gui.ui", self)
            logger.info("Loaded GUI from gui.ui")
            topics = load_topics()
            self.populate_topics_tree(topics)
            self.generateButton.clicked.connect(self.generate_plan)
            self.uploadButton.clicked.connect(self.upload_flow)
            self.latest_replacements = None
            self.latest_doc_preview = None
            logger.info("LessonPlannerApp initialization complete")
        except Exception as e:
            logger.error(f"Failed to initialize LessonPlannerApp: {e}")
            QMessageBox.critical(self, "Initialization Error", f"Failed to initialize: {e}")

    def populate_topics_tree(self, topics):
        logger.debug("Populating topic tree")
        self.topicTree.clear()
        try:
            for grade, chapters in topics.items():
                grade_item = QTreeWidgetItem([grade])
                self.topicTree.addTopLevelItem(grade_item)
                for chapter, details in chapters.items():
                    chapter_item = QTreeWidgetItem([chapter])
                    grade_item.addChild(chapter_item)
                    for subtopic in details.get("subtopics", []):
                        sub_item = QTreeWidgetItem([subtopic])
                        sub_item.setCheckState(0, 0)
                        chapter_item.addChild(sub_item)
            logger.info("Topic tree populated successfully")
        except Exception as e:
            logger.error(f"Error populating topic tree: {e}")

    def get_selected_subtopics(self):
        logger.debug("Retrieving selected subtopics")
        selected = []
        grade = None
        main_topic = None
        try:
            root = self.topicTree.invisibleRootItem()
            for i in range(root.childCount()):
                grade_item = root.child(i)
                if not grade:
                    grade = grade_item.text(0)
                for j in range(grade_item.childCount()):
                    chapter_item = grade_item.child(j)
                    if not main_topic:
                        main_topic = chapter_item.text(0)
                    for k in range(chapter_item.childCount()):
                        sub_item = chapter_item.child(k)
                        if sub_item.checkState(0):
                            selected.append(sub_item.text(0))
            logger.info(f"Selected subtopics: {selected}, Grade: {grade}, Main Topic: {main_topic}")
            return selected, grade, main_topic
        except Exception as e:
            logger.error(f"Error retrieving selected subtopics: {e}")
            return [], None, None

    def generate_plan(self):
        logger.debug("Starting lesson plan generation")
        self.statusbar.showMessage("Generating lesson plan...", 5000)
        week = self.weekInput.text().strip()
        term = self.termInput.text().strip()
        try:
            num_days = int(self.daysInput.text()) if self.daysInput.text().strip() else 4
            if num_days < 1:
                raise ValueError("Number of days must be positive")
        except ValueError as e:
            logger.warning(f"Invalid number of days input, using default (4): {e}")
            self.statusbar.showMessage("Invalid number of days, using default (4)", 5000)
            num_days = 4
        subtopics, grade, main_topic = self.get_selected_subtopics()
        if not all([week, term, subtopics, grade, main_topic]):
            logger.warning("Missing required inputs for plan generation")
            QMessageBox.warning(self, "Input Error", "Please fill all fields and select at least one subtopic.")
            return
        try:
            config = load_config()
            model = config.get("ollama_model", "Lazysniper/HorizaEdu:latest")
            logger.debug(f"Using model {model} for lesson plan generation")
            planner = LessonPlanner(model_name=model)
            output_text, replacements = planner.create_plan(grade, week, term, main_topic, subtopics, num_days)
            self.outputText.setPlainText(output_text)
            self.latest_replacements = replacements
            self.latest_doc_preview = output_text
            logger.info(f"Lesson plan generated with replacements: {list(replacements.keys())}")
            self.statusbar.showMessage("Lesson plan generated. Ready to upload.", 5000)
            QMessageBox.information(self, "Generated", "Lesson plan generated and previewed below. Use 'Upload to Google Docs' to create a doc from template and insert content.")
        except Exception as e:
            logger.error(f"Error generating lesson plan: {e}")
            self.statusbar.showMessage("Plan generation failed!", 5000)
            QMessageBox.critical(self, "Generation Failed", f"An error occurred: {e}")

    def upload_flow(self):
        logger.debug("Starting upload flow")
        if not self.latest_replacements:
            logger.warning("No lesson plan available for upload")
            QMessageBox.warning(self, "No Plan", "Generate a lesson plan first.")
            return
        resp = QMessageBox.question(self, "Upload", "Upload the preview to Google Docs?", QMessageBox.Yes | QMessageBox.No)
        if resp != QMessageBox.Yes:
            logger.info("Upload cancelled by user")
            return
        self.statusbar.showMessage("Uploading to Google Docs...", 5000)
        try:
            # Extract numeric parts for file name
            week = self.weekInput.text().strip()
            term = self.termInput.text().strip()
            _, grade, _ = self.get_selected_subtopics()
            grade_num = re.search(r'\d+', grade) if grade else None
            term_num = re.search(r'\d+', term) if term else None
            week_num = re.search(r'\d+', week) if week else None
            grade_num = grade_num.group(0) if grade_num else "Unknown"
            term_num = term_num.group(0) if term_num else "Unknown"
            week_num = week_num.group(0) if week_num else "Unknown"
            new_name = f"Lesson Plan 2025-26 G.{grade_num} MATH - T{term_num} W{week_num}"
            logger.debug(f"Constructed file name: {new_name}")
            
            creds = google_login()
            logger.debug("Google authentication successful")
            new_doc_id = duplicate_template(creds, self.TEMPLATE_DOC_ID, new_name)
            logger.debug(f"Duplicated template, new doc ID: {new_doc_id}")
            replace_placeholders(creds, new_doc_id, self.latest_replacements)
            logger.debug("Placeholders replaced successfully")
            url = f"https://docs.google.com/document/d/{new_doc_id}/edit"
            self.statusbar.showMessage("Upload successful!", 5000)
            QMessageBox.information(self, "Done", f"Uploaded to Google Docs:\n{url}")
            logger.info(f"Upload successful, document URL: {url}")
        except Exception as e:
            logger.error(f"Upload failed: {e}")
            self.statusbar.showMessage("Upload failed!", 5000)
            QMessageBox.critical(self, "Upload Failed", f"An error occurred: {e}")
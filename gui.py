import logging
import os
import json
import re
from PyQt5 import QtWidgets, uic
from PyQt5.QtWidgets import QMessageBox, QTreeWidgetItem, QProgressDialog
from PyQt5.QtCore import QThread, pyqtSignal, Qt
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

def parse_weeks(week_input):
    logger.debug(f"Parsing week input: {week_input}")
    try:
        if not week_input.strip():
            return [1]  # Default to week 1
        # Handle range (e.g., "1-5") or list (e.g., "1,2,3")
        if '-' in week_input:
            start, end = map(int, week_input.split('-'))
            if start > end:
                raise ValueError("Start week must be less than or equal to end week")
            return list(range(start, end + 1))
        else:
            weeks = [int(w) for w in week_input.split(',') if w.strip()]
            return sorted(set(weeks))  # Remove duplicates and sort
    except Exception as e:
        logger.error(f"Invalid week input: {e}")
        return [1]  # Fallback to single week

class Worker(QThread):
    progress = pyqtSignal(int, int, str)  # Current, total, message
    result = pyqtSignal(list)  # List of (week, main_topic, output_text, replacements)
    error = pyqtSignal(str)  # Error message
    upload_result = pyqtSignal(list)  # List of URLs

    def __init__(self, grade, grade_num, term, weeks, subtopics, main_topics, num_days, show_preview, creds=None):
        super().__init__()
        self.grade = grade
        self.grade_num = grade_num
        self.term = term
        self.weeks = weeks
        self.subtopics = subtopics  # Flat list of all subtopics
        self.main_topics = main_topics  # List of main topics for display
        self.num_days = num_days
        self.show_preview = show_preview
        self.creds = creds
        self.config = load_config()
        self.model = self.config.get("ollama_model", "gpt-oss:20b")

    def run(self):
        try:
            total_steps = len(self.weeks)
            current_step = 0
            results = []
            main_topic = f"Combined: {', '.join(self.main_topics)}" if len(self.main_topics) > 1 else self.main_topics[0]
            for week in self.weeks:
                current_step += 1
                self.progress.emit(current_step, total_steps, f"Generating plan for Week {week}")
                # Slice subtopics for this week
                start_idx = (week - self.weeks[0]) * self.num_days
                week_subtopics = self.subtopics[start_idx:start_idx + self.num_days]
                if not week_subtopics:
                    week_subtopics = self.subtopics[:self.num_days]  # Cycle if needed
                logger.debug(f"Week {week}: Using subtopics {week_subtopics}")
                planner = LessonPlanner(model_name=self.model)
                output_text, replacements = planner.create_plan(
                    self.grade, str(week), self.term, main_topic, week_subtopics, self.num_days, self.grade_num
                )
                results.append((week, main_topic, output_text, replacements))
            self.result.emit(results)
        except Exception as e:
            logger.error(f"Worker error during generation: {e}")
            self.error.emit(str(e))

    def upload(self):
        try:
            total_steps = len(self.weeks)
            current_step = 0
            urls = []
            term_num = re.search(r'\d+', self.term).group(0) if re.search(r'\d+', self.term) else "Unknown"
            for week, _, _, replacements in self.results:
                current_step += 1
                self.progress.emit(current_step, total_steps, f"Uploading plan for Week {week}")
                new_name = f"Lesson Plan 2025-26 G.{self.grade_num} MATH - T{term_num} W{week}"
                logger.debug(f"Constructed file name: {new_name}")
                new_doc_id = duplicate_template(self.creds, LessonPlannerApp.TEMPLATE_DOC_ID, new_name)
                replace_placeholders(self.creds, new_doc_id, replacements)
                urls.append(f"https://docs.google.com/document/d/{new_doc_id}/edit")
            self.upload_result.emit(urls)
        except Exception as e:
            logger.error(f"Worker error during upload: {e}")
            self.error.emit(str(e))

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
            self.latest_results = []  # List of (week, main_topic, output_text, replacements)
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
        subtopics = []
        main_topics = []
        grade = None
        grade_num = "Unknown"
        try:
            root = self.topicTree.invisibleRootItem()
            for i in range(root.childCount()):
                grade_item = root.child(i)
                if not grade:
                    grade = grade_item.text(0)
                    grade_num = re.search(r'\d+', grade).group(0) if re.search(r'\d+', grade) else "Unknown"
                for j in range(grade_item.childCount()):
                    chapter_item = grade_item.child(j)
                    chapter_subtopics = []
                    for k in range(chapter_item.childCount()):
                        sub_item = chapter_item.child(k)
                        if sub_item.checkState(0):
                            chapter_subtopics.append(sub_item.text(0))
                    if chapter_subtopics:
                        main_topics.append(chapter_item.text(0))
                        subtopics.extend(chapter_subtopics)
            if main_topics:
                logger.info(f"Multiple chapters selected: {main_topics}")
            logger.info(f"Selected subtopics: {subtopics}, Main Topics: {main_topics}, Grade: {grade}, Grade Number: {grade_num}")
            return subtopics, main_topics, grade, grade_num
        except Exception as e:
            logger.error(f"Error retrieving selected subtopics: {e}")
            return [], [], None, "Unknown"

    def generate_plan(self):
        logger.debug("Starting lesson plan generation")
        self.statusbar.showMessage("Preparing to generate lesson plans...", 5000)
        term = self.termInput.text().strip()
        week_input = self.weekInput.text().strip()
        show_preview = self.previewCheckBox.isChecked()
        try:
            num_days = int(self.daysInput.text()) if self.daysInput.text().strip() else 4
            if num_days != 4:
                logger.warning(f"Number of days set to {num_days}, forcing to 4 as per requirement")
                num_days = 4
        except ValueError as e:
            logger.warning(f"Invalid number of days input, using default (4): {e}")
            self.statusbar.showMessage("Invalid number of days, using 4", 5000)
            num_days = 4
        weeks = parse_weeks(week_input)
        subtopics, main_topics, grade, grade_num = self.get_selected_subtopics()
        if not all([term, weeks, subtopics, main_topics, grade, grade_num]):
            logger.warning("Missing required inputs for plan generation")
            QMessageBox.warning(self, "Input Error", "Please fill all fields and select at least one subtopic.")
            return
        num_plans = len(weeks)
        if num_plans > 1 or len(main_topics) > 1:
            resp = QMessageBox.question(
                self, "Confirm",
                f"Generating {num_plans} lesson plans for {len(main_topics)} chapter(s) across {len(weeks)} week(s). Continue?",
                QMessageBox.Yes | QMessageBox.No
            )
            if resp != QMessageBox.Yes:
                logger.info("Generation cancelled by user")
                return
        # Store inputs for upload_flow
        self.grade = grade
        self.grade_num = grade_num
        self.term = term
        self.weeks = weeks
        self.subtopics = subtopics
        self.main_topics = main_topics
        # Start worker thread
        self.progress_dialog = QProgressDialog("Generating lesson plans...", "Cancel", 0, num_plans, self)
        self.progress_dialog.setWindowModality(Qt.WindowModal)
        self.worker = Worker(grade, grade_num, term, weeks, subtopics, main_topics, num_days, show_preview)
        self.worker.progress.connect(self.update_progress)
        self.worker.result.connect(self.handle_generation_result)
        self.worker.error.connect(self.handle_error)
        self.worker.start()

    def update_progress(self, current, total, message):
        self.progress_dialog.setValue(current)
        self.progress_dialog.setLabelText(message)
        self.statusbar.showMessage(message, 5000)
        if current >= total:
            self.progress_dialog.close()

    def handle_generation_result(self, results):
        self.latest_results = results
        if self.previewCheckBox.isChecked():
            preview_text = ""
            for week, main_topic, output_text, _ in results:
                preview_text += f"=== Plan for Week {week} ===\n{output_text}\n\n"
            self.outputText.setPlainText(preview_text)
            self.statusbar.showMessage("Lesson plans generated. Ready to upload.", 5000)
            QMessageBox.information(
                self, "Generated",
                f"Generated {len(results)} lesson plans. Previewed below. Use 'Upload to Google Docs' to create docs."
            )
        else:
            self.upload_flow()

    def handle_error(self, error_message):
        self.progress_dialog.close()
        logger.error(f"Generation failed: {error_message}")
        self.statusbar.showMessage("Generation failed!", 5000)
        QMessageBox.critical(self, "Generation Failed", f"An error occurred: {error_message}")

    def upload_flow(self):
        logger.debug("Starting upload flow")
        if not self.latest_results:
            logger.warning("No lesson plans available for upload")
            QMessageBox.warning(self, "No Plans", "Generate lesson plans first.")
            return
        resp = QMessageBox.question(
            self, "Upload",
            f"Upload {len(self.latest_results)} lesson plans to Google Docs?",
            QMessageBox.Yes | QMessageBox.No
        )
        if resp != QMessageBox.Yes:
            logger.info("Upload cancelled by user")
            return
        try:
            creds = google_login()
            self.worker = Worker(self.grade, self.grade_num, self.term, self.weeks, self.subtopics, self.main_topics, 4, self.previewCheckBox.isChecked(), creds)
            self.worker.results = self.latest_results
            self.progress_dialog = QProgressDialog("Uploading lesson plans...", "Cancel", 0, len(self.latest_results), self)
            self.progress_dialog.setWindowModality(Qt.WindowModal)
            self.worker.progress.connect(self.update_progress)
            self.worker.upload_result.connect(self.handle_upload_result)
            self.worker.error.connect(self.handle_error)
            self.worker.upload()
        except Exception as e:
            logger.error(f"Upload initialization failed: {e}")
            self.statusbar.showMessage("Upload failed!", 5000)
            QMessageBox.critical(self, "Upload Failed", f"An error occurred: {e}")

    def handle_upload_result(self, urls):
        self.progress_dialog.close()
        self.statusbar.showMessage("Upload successful!", 5000)
        url_list = "\n".join(urls)
        QMessageBox.information(self, "Done", f"Uploaded {len(urls)} documents to Google Docs:\n{url_list}")
        logger.info(f"Upload successful, document URLs:\n{url_list}")

import logging
import os
import json
import re
from PyQt5 import QtWidgets, uic
from PyQt5.QtWidgets import QMessageBox, QTreeWidgetItem, QProgressDialog, QListWidgetItem, QProgressBar, QLabel, QWidget, QHBoxLayout, QVBoxLayout, QCheckBox, QPushButton
from PyQt5.QtCore import QThread, pyqtSignal, Qt, QSize
from PyQt5.QtGui import QIcon, QFont
from planner import LessonPlanner, load_config
from auth import google_login
from gdocs import duplicate_template, replace_placeholders
from notifications import Toast, JobStatus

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
    upload_result = pyqtSignal(list, list)  # List of URLs, list of failed weeks
    task_complete = pyqtSignal(str)  # Signal for task completion (generation or upload)
    error = pyqtSignal(str, str)  # Error message, Error type (generation/upload/auth)
    status = pyqtSignal(str, str)  # Status message, Status type (info/warning/error/success)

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
        self._cancelled = False

    def run(self):
        try:
            total_steps = max(1, len(self.weeks) * 2)  # 2 steps per week (generation + upload)
            current_step = 0
            results = []
            try:
                main_topic = f"Combined: {', '.join(self.main_topics)}" if len(self.main_topics) > 1 else self.main_topics[0]
            except Exception:
                main_topic = self.main_topics[0] if self.main_topics else ""

            for week in self.weeks:
                if self._cancelled:
                    logger.info("Worker cancelled during generation loop")
                    break
                current_step += 1
                self.progress.emit(current_step, total_steps, f"Generating lesson plan for Week {week}")
                self.status.emit(f"Processing Week {week} ({current_step}/{total_steps})", "info")

                # Slice subtopics for this week
                start_idx = (week - self.weeks[0]) * self.num_days
                week_subtopics = self.subtopics[start_idx:start_idx + self.num_days]
                if not week_subtopics:
                    week_subtopics = self.subtopics[:self.num_days]  # Cycle if needed
                logger.debug(f"Week {week}: Using subtopics {week_subtopics}")
                planner = LessonPlanner(model_name=self.model)

                try:
                    output_text, replacements = planner.create_plan(
                        self.grade, str(week), self.term, main_topic, week_subtopics, self.num_days, self.grade_num
                    )
                    results.append((week, main_topic, output_text, replacements))
                    self.status.emit(f"Successfully generated plan for Week {week}", "info")
                except Exception as e:
                    error_msg = f"Failed to generate plan for Week {week}: {str(e)}"
                    logger.error(error_msg)
                    self.status.emit(error_msg, "error")
                    self.error.emit(error_msg, "generation")
                    # continue to next week instead of aborting all
                    continue

            if results:
                self.result.emit(results)
                self.task_complete.emit("generation")
                if not self.show_preview and not self._cancelled:
                    self.upload(results)
            else:
                error_msg = "No lesson plans were generated successfully"
                logger.error(error_msg)
                self.status.emit(error_msg, "error")
                self.error.emit(error_msg, "generation")

        except Exception as e:
            logger.exception(f"Worker error during generation: {e}")
            error_msg = f"Critical error during plan generation: {str(e)}"
            self.status.emit(error_msg, "error")
            self.error.emit(error_msg, "generation")

    def upload(self, results):
        try:
            total_steps = max(1, len(self.weeks) * 2)
            current_step = len(self.weeks)
            urls = []
            failed_weeks = []

            try:
                term_num = re.search(r'\d+', str(self.term)).group(0)
            except Exception:
                term_num = "Unknown"
                self.status.emit("Warning: Could not parse term number from term input", "warning")

            for week, _, _, replacements in results:
                if self._cancelled:
                    logger.info("Worker cancelled during upload loop")
                    break
                current_step += 1
                self.progress.emit(current_step, total_steps, f"Uploading lesson plan for Week {week} to Google Docs")
                self.status.emit(f"Processing upload for Week {week} ({current_step}/{total_steps})", "info")

                # Ensure grade number is numeric if possible for naming
                grade_display = self.grade_num
                m = re.search(r'\d+', str(grade_display))
                if m:
                    grade_display = m.group(0)
                new_name = f"Lesson Plan 2025-26 G.{grade_display} MATH - T{term_num} W{week}"
                logger.debug(f"Constructed file name: {new_name}")

                try:
                    self.status.emit(f"Creating new document: {new_name}", "info")
                    new_doc_id = duplicate_template(self.creds, LessonPlannerApp.TEMPLATE_DOC_ID, new_name)
                    self.status.emit(f"Updating content for Week {week}", "info")
                    replace_placeholders(self.creds, new_doc_id, replacements)
                    urls.append(f"https://docs.google.com/document/d/{new_doc_id}/edit")
                    self.status.emit(f"Successfully uploaded Week {week} lesson plan", "success")
                    logger.info(f"Successfully uploaded plan for Week {week}: {new_doc_id}")
                except Exception as e:
                    error_msg = f"Failed to upload Week {week} lesson plan: {str(e)}"
                    logger.error(error_msg)
                    self.status.emit(error_msg, "error")
                    self.error.emit(error_msg, "upload")
                    failed_weeks.append(week)
                    # Emit warnings for common issues
                    if "insufficient permission" in str(e).lower():
                        self.status.emit("Please check your Google Drive permissions", "warning")
                    elif "quota" in str(e).lower():
                        self.status.emit("Google Drive quota exceeded. Try again later.", "warning")

            self.upload_result.emit(urls, failed_weeks)
            self.task_complete.emit("upload")

        except Exception as e:
            logger.exception(f"Worker error during upload: {e}")
            error_msg = f"Critical error during upload process: {str(e)}"
            self.status.emit(error_msg, "error")
            self.error.emit(error_msg, "upload")

    def cancel(self):
        """Request cancellation of this worker. Long-running operations should check self._cancelled."""
        logger.debug("Worker cancel requested")
        self._cancelled = True

class LessonPlannerApp(QtWidgets.QMainWindow):
    TEMPLATE_DOC_ID = "12e6qwrMHyWA0wE_xoC_TbP_s0GisJ5Ta9Zi9sh7bf64"

    def __init__(self):
        super().__init__()
        logger.debug("Initializing LessonPlannerApp")
        try:
            uic.loadUi("gui.ui", self)
            # Initialize toast notification system
            self.toast = Toast(self)
            logger.info("Loaded GUI from gui.ui")
            topics = load_topics()
            self.populate_topics_tree(topics)
            self.generateButton.clicked.connect(self.generate_plan)
            self.uploadButton.clicked.connect(self.upload_flow)
            # Queue UI buttons
            try:
                self.addToQueueButton.clicked.connect(self.add_to_queue)
                self.runQueueButton.clicked.connect(self.run_queue)
                self.stopQueueButton.clicked.connect(self.cancel_queue)
            except Exception:
                logger.debug("Queue buttons not found in UI; skipping connection")
            # Initialize queue
            self.queue = []  # list of job dicts
            self._queue_processing = False
            self._queue_index = 0
            self.queued_run_results = []
            # Initialize queue UI elements if not present
            try:
                self.queueStatusLabel.setText("Queue: idle")
                self.queueProgressBar.setValue(0)
            except Exception:
                logger.debug("Queue status widgets not found")
            # Load persisted queue if present
            try:
                self.load_queue()
            except Exception as e:
                logger.debug(f"No persisted queue or failed to load: {e}")
            self.latest_results = []  # List of (week, main_topic, output_text, replacements)
            self.progress_dialog = None  # Initialize progress dialog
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
                # We only set the grade when we find selected subtopics in that grade.
                for j in range(grade_item.childCount()):
                    chapter_item = grade_item.child(j)
                    chapter_subtopics = []
                    for k in range(chapter_item.childCount()):
                        sub_item = chapter_item.child(k)
                        if sub_item.checkState(0):
                            chapter_subtopics.append(sub_item.text(0))
                    if chapter_subtopics:
                        # If grade not yet determined, set it to the grade that contains selections
                        if not grade:
                            grade = grade_item.text(0)
                            grade_num = re.search(r'\d+', grade).group(0) if re.search(r'\d+', grade) else "Unknown"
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
        total_steps = num_plans * 2  # 2 steps per week (generation + upload)
        self.progress_dialog = QProgressDialog("Starting lesson plan generation...", "Cancel", 0, total_steps, self)
        self.progress_dialog.setWindowModality(Qt.WindowModal)
        self.progress_dialog.setMinimumDuration(0)  # Show immediately
        self.worker = Worker(grade, grade_num, term, weeks, subtopics, main_topics, num_days, False)  # Always upload without preview
        self.worker.progress.connect(self.update_progress)
        self.worker.result.connect(self.handle_generation_result)
        self.worker.error.connect(self.handle_error)
        self.worker.task_complete.connect(self.handle_task_complete)
        self.worker.start()

    def add_to_queue(self):
        """Add the current inputs as a job to the queue (does not start processing)."""
        logger.debug("Adding job to queue")
        term = self.termInput.text().strip()
        week_input = self.weekInput.text().strip()
        try:
            num_days = int(self.daysInput.text()) if self.daysInput.text().strip() else 4
        except ValueError:
            num_days = 4
        weeks = parse_weeks(week_input)
        subtopics, main_topics, grade, grade_num = self.get_selected_subtopics()
        if not all([term, weeks, subtopics, main_topics, grade, grade_num]):
            QMessageBox.warning(self, "Input Error", "Please fill all fields and select at least one subtopic before adding to the queue.")
            return
        job = {
            'grade': grade,
            'grade_num': grade_num,
            'term': term,
            'weeks': weeks,
            'subtopics': subtopics,
            'main_topics': main_topics,
            'num_days': num_days,
            'upload': True  # Default to upload enabled
        }
        # Append to internal queue and create UI item
        self.queue.append(job)
        try:
            self._add_queue_item_widget(job)
        except Exception as e:
            logger.warning(f"Failed to add queue widget: {e}")
        # Clear selections in the topic tree after adding
        try:
            root = self.topicTree.invisibleRootItem()
            for i in range(root.childCount()):
                grade_item = root.child(i)
                for j in range(grade_item.childCount()):
                    chapter_item = grade_item.child(j)
                    for k in range(chapter_item.childCount()):
                        chapter_item.child(k).setCheckState(0, 0)
        except Exception:
            pass
        self.save_queue()
        self.statusbar.showMessage("Job added to queue", 4000)

    def _add_queue_item_widget(self, job, add_to_internal=False):
        """Create a QListWidgetItem with a custom widget showing upload toggle, progress and status."""
        item_text = f"T{job['term']} | G{job['grade_num']} | Weeks: {','.join(map(str, job['weeks']))} | Chapters: {len(job['main_topics'])} | Subtopics: {len(job['subtopics'])}"
        item = QListWidgetItem()
        # Create compact widget: title (bold, larger) | upload checkbox | cancel button
        widget = QWidget()
        outer = QHBoxLayout()
        outer.setContentsMargins(6, 6, 6, 6)
        outer.setSpacing(8)

        title = QLabel(item_text)
        # Bigger font and stretch
        f = QFont()
        f.setPointSize(10)
        f.setBold(True)
        title.setFont(f)
        title.setWordWrap(False)
        title.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Preferred)

        # small progress + status on right
        right_v = QVBoxLayout()
        right_v.setSpacing(4)

        status = QLabel("idle")
        status.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        status.setStyleSheet('color: #555')

        progress = QProgressBar()
        progress.setMinimum(0)
        progress.setMaximum(100)
        progress.setValue(0)
        progress.setFixedHeight(12)
        progress.setTextVisible(False)

        # Upload checkbox
        upload_cb = QCheckBox()
        upload_cb.setChecked(bool(job.get('upload', False)))
        upload_cb.setToolTip('Upload this job to Google Docs')
        upload_cb.stateChanged.connect(lambda state, j=job: self._on_item_upload_toggled(j, state))

        # Cancel button for this item
        cancel_btn = QPushButton()
        cancel_btn.setIcon(QIcon())
        cancel_btn.setText('⏹')
        cancel_btn.setFixedSize(QSize(28, 24))
        cancel_btn.setToolTip('Cancel this job')
        def on_cancel_clicked(_checked=False, item_job=job, it=item):
            # mark cancelled in job and update UI
            item_job['cancelled'] = True
            self.save_queue()
            refs = getattr(it, '_widget_refs', None)
            if refs:
                refs['status'].setText('cancelled')
                refs['title'].setStyleSheet('color: #a00')
            # if this is the current running job, cancel worker
            if getattr(self, '_queue_index', None) is not None and self._queue_index < len(self.queue) and self.queue[self._queue_index] is item_job:
                try:
                    if hasattr(self, 'worker') and self.worker is not None:
                        self.worker.cancel()
                except Exception:
                    pass

        cancel_btn.clicked.connect(on_cancel_clicked)

        # Delete button for this item
        delete_btn = QPushButton()
        delete_btn.setIcon(QIcon())
        delete_btn.setText('🗑')
        delete_btn.setFixedSize(QSize(28, 24))
        delete_btn.setToolTip('Delete this job')
        def on_delete_clicked(_checked=False, item_job=job, it=item):
            # If this is the current running job, don't allow deletion
            if getattr(self, '_queue_index', None) is not None and self._queue_index < len(self.queue) and self.queue[self._queue_index] is item_job:
                QMessageBox.warning(self, "Cannot Delete", "Cannot delete a job that is currently running")
                return
            # Remove from both queue list widget and internal queue
            row = self.queueList.row(it)
            if row >= 0:
                self.queueList.takeItem(row)
            try:
                self.queue.remove(item_job)
            except ValueError:
                pass
            self.save_queue()
            # Update queue progress if needed
            if getattr(self, '_queue_index', None) is not None:
                try:
                    total_jobs = max(1, len(self.queue))
                    done = self._queue_index
                    percent = int((done / total_jobs) * 100)
                    self.queueProgressBar.setValue(percent)
                    self.queueStatusLabel.setText(f"Queue: {done}/{total_jobs} completed")
                except Exception:
                    pass

        delete_btn.clicked.connect(on_delete_clicked)

        # Build layouts with explicit stretches so the progress bar aligns right
        # Title expands to fill available space; controls keep fixed size
        upload_cb.setFixedWidth(24)
        cancel_btn.setFixedSize(QSize(28, 24))
        progress.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        title.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Preferred)
        right_v.setContentsMargins(0, 0, 0, 0)
        right_v.setSpacing(2)
        # Add widgets with stretch factors: title gets the stretch so progress sits to the right consistently
        outer.addWidget(title, 1)
        outer.addWidget(upload_cb, 0)
        right_v.addWidget(status, 0, Qt.AlignRight)
        right_v.addWidget(progress, 0)
        outer.addLayout(right_v, 0)
        outer.addWidget(cancel_btn, 0)
        outer.addWidget(delete_btn, 0)

        widget.setLayout(outer)

        # Store widget refs on item via setData
        item.setData(Qt.UserRole, job)
        self.queueList.addItem(item)
        self.queueList.setItemWidget(item, widget)
        # Ensure the QListWidget reserves enough space for the custom widget
        try:
            widget.setMinimumHeight(56)
            item.setSizeHint(widget.sizeHint())
        except Exception:
            pass
        # Save widget refs for easy access
        try:
            item._widget_refs = {'title': title, 'upload_cb': upload_cb, 'status': status, 'progress': progress, 'cancel_btn': cancel_btn, 'delete_btn': delete_btn}
        except Exception:
            pass
        return item

    def run_queue(self):
        """Start processing all queued jobs sequentially."""
        logger.debug("Run queue requested")
        if not self.queue:
            QMessageBox.information(self, "Queue Empty", "No jobs in the queue. Add jobs before running the queue.")
            return
        # Determine if any job requires upload; we'll attempt login if needed
        creds = None
        any_uploads = any(job.get('upload', False) for job in self.queue)
        if any_uploads:
            try:
                creds = google_login()
            except Exception as e:
                logger.error(f"Google login failed before running queue: {e}")
                # Ask user whether to continue without uploads or abort
                resp = QMessageBox.question(self, "Google Login Failed", "Google login failed. Continue without uploading (uploads will be skipped) or cancel the queue?", QMessageBox.Yes | QMessageBox.No)
                if resp == QMessageBox.Yes:
                    # disable uploads for all jobs
                    for job in self.queue:
                        job['upload'] = False
                else:
                    return
        # Disable UI controls while queue runs
        self.generateButton.setEnabled(False)
        self.uploadButton.setEnabled(False)
        self.addToQueueButton.setEnabled(False)
        self.runQueueButton.setEnabled(False)
        self._queue_processing = True
        self._queue_index = 0
        self._queue_creds = creds
        self._queue_upload = True if creds else False
        self.queued_run_results = []
        # Initialize queue progress UI
        try:
            self.queueStatusLabel.setText(f"Queue: running ({len(self.queue)} job(s))")
            self.queueProgressBar.setValue(0)
        except Exception:
            pass
        # Start first job
        self.start_next_queue_job()

    def start_next_queue_job(self):
        # Skip cancelled jobs
        while self._queue_index < len(self.queue) and self.queue[self._queue_index].get('cancelled'):
            # mark UI if present
            try:
                item = self.queueList.item(self._queue_index)
                if item:
                    refs = getattr(item, '_widget_refs', None)
                    if refs:
                        refs['status'].setText('cancelled')
                        refs['title'].setStyleSheet('color: #a00')
            except Exception:
                pass
            self._queue_index += 1

        if self._queue_index >= len(self.queue):
            # Finished all jobs
            self._queue_processing = False
            self.generateButton.setEnabled(True)
            self.uploadButton.setEnabled(True)
            self.addToQueueButton.setEnabled(True)
            self.runQueueButton.setEnabled(True)
            self.queue.clear()
            try:
                self.queueList.clear()
            except Exception:
                pass
            try:
                self.queueStatusLabel.setText("Queue: idle")
                self.queueProgressBar.setValue(100)
            except Exception:
                pass
            QMessageBox.information(self, "Queue Finished", "All queued jobs have completed.")
            return
        job = self.queue[self._queue_index]
        logger.info(f"Starting queued job {self._queue_index+1}/{len(self.queue)}: Term {job['term']} Weeks {job['weeks']}")
        # Start a Worker for this job
        creds = self._queue_creds if job.get('upload', False) else None
        self.worker = Worker(job['grade'], job['grade_num'], job['term'], job['weeks'], job['subtopics'], job['main_topics'], job['num_days'], False, creds)  # Always set preview to False
        # connect worker progress to both main progress dialog and per-item progress
        self.worker.progress.connect(self.update_progress)
        self.worker.progress.connect(self._update_current_item_progress)
        self.worker.result.connect(self._append_queue_results)
        self.worker.error.connect(self.handle_error)
        self.worker.task_complete.connect(self._on_queue_task_complete)
        # Run in thread
        self.worker.start()
        # Update queue list item to show running
        try:
            item = self.queueList.item(self._queue_index)
            if item:
                # update widget status
                refs = getattr(item, '_widget_refs', None)
                if refs:
                    refs['status'].setText('running')
                    refs['progress'].setValue(0)
                    refs['title'].setStyleSheet('color: #d09a00')
                else:
                    item.setText("⏳ " + item.text())
                    item.setForeground(Qt.darkYellow)
        except Exception:
            pass

    def _append_queue_results(self, results):
        # results is a list of tuples for the job
        logger.debug(f"Appending results from queued job: {len(results)} plan(s)")
        self.queued_run_results.extend(results)
        # save queued run results for reference
        self.save_queue()

    def _update_current_item_progress(self, current, total, message):
        """Update the per-item progress bar and status for the currently running job."""
        try:
            idx = self._queue_index
            item = self.queueList.item(idx)
            if not item:
                return
            refs = getattr(item, '_widget_refs', None)
            if refs:
                # compute percent
                try:
                    percent = int((current / total) * 100) if total else 0
                except Exception:
                    percent = 0
                refs['progress'].setValue(percent)
                refs['status'].setText(message)
        except Exception:
            pass

    def save_queue(self):
        """Persist the queue to disk as JSON."""
        try:
            data = []
            for job in self.queue:
                # Ensure JSON serializable (no widgets)
                data.append({
                    'grade': job.get('grade'),
                    'grade_num': job.get('grade_num'),
                    'term': job.get('term'),
                    'weeks': job.get('weeks'),
                    'subtopics': job.get('subtopics'),
                    'main_topics': job.get('main_topics'),
                    'num_days': job.get('num_days'),
                    'upload': job.get('upload', False),
                    'cancelled': job.get('cancelled', False)
                })
            with open('queue.json', 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            logger.debug('Queue saved to queue.json')
        except Exception as e:
            logger.error(f'Failed to save queue: {e}')

    def load_queue(self):
        """Load persisted queue from disk and reconstruct UI items."""
        if not os.path.exists('queue.json'):
            return
        try:
            with open('queue.json', 'r', encoding='utf-8') as f:
                data = json.load(f)
            # Clear current queue UI
            try:
                self.queueList.clear()
            except Exception:
                pass
            self.queue = []
            for job in data:
                # validate job structure
                if not job.get('term'):
                    continue
                self.queue.append(job)
                self._add_queue_item_widget(job)
            logger.debug('Queue loaded from queue.json')
        except Exception as e:
            logger.error(f'Failed to load queue: {e}')

    def cancel_queue(self):
        """Request cancellation of the running queue and stop the current worker."""
        logger.info('Cancel queue requested by user')
        try:
            if hasattr(self, 'worker') and self.worker is not None:
                try:
                    self.worker.cancel()
                except Exception:
                    pass
            # mark remaining items as cancelled
            try:
                item = self.queueList.item(self._queue_index)
                if item:
                    refs = getattr(item, '_widget_refs', None)
                    if refs:
                        refs['status'].setText('cancelled')
                        refs['title'].setStyleSheet('color: #a00')
            except Exception:
                pass
            # re-enable UI
            self.generateButton.setEnabled(True)
            self.uploadButton.setEnabled(True)
            self.addToQueueButton.setEnabled(True)
            self.runQueueButton.setEnabled(True)
            self._queue_processing = False
            self.save_queue()
            QMessageBox.information(self, 'Queue Cancelled', 'The queued run has been cancelled.')
        except Exception as e:
            logger.error(f'Error cancelling queue: {e}')

    def _on_queue_task_complete(self, task_type):
        logger.debug(f"Queued job {self._queue_index+1} task_complete received: {task_type}")
        sender = self.sender()
        # Decide when a job is fully complete:
        # - If task_type == 'upload' -> job finished
        # - If task_type == 'generation' and worker.show_preview is True -> job finished
        job_finished = False
        try:
            worker_obj = sender
            show_preview = getattr(worker_obj, 'show_preview', False)
            if task_type == 'upload':
                job_finished = True
            elif task_type == 'generation' and show_preview:
                job_finished = True
        except Exception:
            # Fallback: treat generation as finished
            if task_type == 'generation':
                job_finished = True

        if job_finished:
            # Mark as done in the list widget (if present)
            try:
                item = self.queueList.item(self._queue_index)
                if item:
                    text = item.text()
                    # Remove running prefix if present
                    if text.startswith('⏳ '):
                        text = text[2:]
                    refs = getattr(item, '_widget_refs', None)
                    if refs:
                        refs['status'].setText('done')
                        refs['progress'].setValue(100)
                        refs['title'].setStyleSheet('color: #0b6623')
                    else:
                        item.setText('✅ ' + text)
                        item.setForeground(Qt.darkGreen)
            except Exception:
                pass
            # Advance index and update overall progress
            self._queue_index += 1
            # update queue progress bar
            try:
                total_jobs = max(1, len(self.queue))
                done = self._queue_index
                percent = int((done / total_jobs) * 100)
                self.queueProgressBar.setValue(percent)
                self.queueStatusLabel.setText(f"Queue: {done}/{total_jobs} completed")
            except Exception:
                pass
            # Continue to next job
            if self._queue_index < len(self.queue):
                self.start_next_queue_job()
            else:
                # Re-enable UI and finalize
                self.generateButton.setEnabled(True)
                self.uploadButton.setEnabled(True)
                self.addToQueueButton.setEnabled(True)
                self.runQueueButton.setEnabled(True)
                try:
                    self.queueStatusLabel.setText('Queue: idle')
                    self.queueProgressBar.setValue(100)
                except Exception:
                    pass
                QMessageBox.information(self, "Queue Finished", "All queued jobs have completed.")
                # Clear queue data
                self.queue.clear()
                try:
                    self.queueList.clear()
                except Exception:
                    pass
                # Persist cleared queue
                self.save_queue()
        else:
            logger.debug("Job not yet finished; waiting for upload or final generation step")

    def update_progress(self, current, total, message):
        if self.progress_dialog is not None:
            self.progress_dialog.setValue(current)
            self.progress_dialog.setLabelText(message)
            self.statusbar.showMessage(message, 5000)

    def handle_generation_result(self, results):
        self.latest_results = results
        self.statusbar.showMessage("Lesson plans generated. Starting upload...", 5000)
        # Progress dialog closes via task_complete signal

    def handle_error(self, error_message, error_type="error"):
        """Handle errors emitted by Worker. Accepts (message, type)."""
        try:
            logger.error(f"Task failed ({error_type}): {error_message}")
            self.statusbar.showMessage("Task failed!", 5000)
            # show toast if available
            if hasattr(self, 'toast'):
                try:
                    self.toast.showMessage(error_message, JobStatus.FAILED)
                except Exception:
                    pass
            QMessageBox.critical(self, "Task Failed", f"An error occurred: {error_message}")
        except Exception:
            logger.exception("Exception in handle_error")

    def handle_status(self, message, status_type="info"):
        """Display non-fatal status updates from workers."""
        try:
            # Map to JobStatus where possible
            mapping = {
                'info': JobStatus.IN_PROGRESS,
                'warning': JobStatus.PENDING,
                'error': JobStatus.FAILED,
                'success': JobStatus.COMPLETED
            }
            js = mapping.get(status_type, JobStatus.IN_PROGRESS)
            self.statusbar.showMessage(message, 5000)
            if hasattr(self, 'toast'):
                try:
                    self.toast.showMessage(message, js)
                except Exception:
                    pass
        except Exception:
            logger.exception("Exception in handle_status")

    def handle_task_complete(self, task_type):
        if task_type == "upload":
            if self.progress_dialog is not None:
                self.progress_dialog.close()
                self.progress_dialog = None
        if task_type == "generation":
            self.upload_flow()

    def upload_flow(self):
        logger.debug("Starting upload flow")
        if not self.latest_results:
            logger.warning("No lesson plans available for upload")
            QMessageBox.warning(self, "No Plans", "Generate lesson plans first.")
            return

        try:
            creds = google_login()
        except Exception as e:
            logger.error(f"Google login failed: {e}")
            # Ask user whether to continue without uploads or abort
            resp = QMessageBox.question(self, "Google Login Failed",
                                        "Google login failed. Continue without uploading (uploads will be skipped) or cancel?",
                                        QMessageBox.Yes | QMessageBox.No)
            if resp == QMessageBox.Yes:
                creds = None
                for job in []:
                    pass
            else:
                return

        try:
            total_steps = max(1, len(self.weeks) * 2)
            if not self.progress_dialog:
                self.progress_dialog = QProgressDialog("Starting upload to Google Docs...", "Cancel", 0, total_steps, self)
                self.progress_dialog.setWindowModality(Qt.WindowModal)
                self.progress_dialog.setMinimumDuration(0)

            # Create worker for upload and run upload synchronously on this object (it will emit signals)
            self.worker = Worker(self.grade, self.grade_num, self.term, self.weeks, self.subtopics, self.main_topics, 4, False, creds)
            self.worker.progress.connect(self.update_progress)
            self.worker.upload_result.connect(self.handle_upload_result)
            self.worker.error.connect(self.handle_error)
            self.worker.status.connect(self.handle_status)
            self.worker.task_complete.connect(self.handle_task_complete)

            # Call upload (this was previously synchronous in the app); run in a separate thread if desired.
            # For now call directly to reuse existing logic.
            self.worker.upload(self.latest_results)

        except Exception as e:
            logger.exception(f"Upload initialization failed: {e}")
            self.statusbar.showMessage("Upload failed!", 5000)
            QMessageBox.critical(self, "Upload Failed", f"An error occurred: {e}")

    def handle_upload_result(self, urls, failed_weeks):
        """Handle upload results emitted by Worker.upload."""
        try:
            if self.progress_dialog is not None:
                try:
                    self.progress_dialog.close()
                except Exception:
                    pass
                self.progress_dialog = None

            self.statusbar.showMessage("Upload completed!", 5000)
            message = ""
            if urls:
                message = f"Uploaded {len(urls)} documents to Google Docs:\n{'\n'.join(urls)}"
            else:
                message = "No documents were uploaded."
            if failed_weeks:
                message += f"\nFailed to upload for Week(s): {', '.join(map(str, failed_weeks))}"
            QMessageBox.information(self, "Upload Result", message)
            logger.info(f"Upload completed, document URLs: {urls}, Failed weeks: {failed_weeks}")
        except Exception as e:
            logger.exception(f"Error handling upload result: {e}")
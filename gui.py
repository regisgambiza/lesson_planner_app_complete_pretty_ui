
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
    upload_result = pyqtSignal(list, list)  # List of URLs, list of failed weeks
    task_complete = pyqtSignal(str)  # Signal for task completion (generation or upload)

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
            total_steps = len(self.weeks) * (2 if not self.show_preview else 1)  # 2 steps per week if uploading, 1 if preview
            current_step = 0
            results = []
            main_topic = f"Combined: {', '.join(self.main_topics)}" if len(self.main_topics) > 1 else self.main_topics[0]
            for week in self.weeks:
                if self._cancelled:
                    logger.info("Worker cancelled during generation loop")
                    break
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
            self.task_complete.emit("generation")
            if not self.show_preview and not self._cancelled:
                self.upload(results)
        except Exception as e:
            logger.error(f"Worker error during generation: {e}")
            self.error.emit(str(e))

    def upload(self, results):
        try:
            total_steps = len(self.weeks) * 2  # Total steps for generation + upload
            current_step = len(self.weeks)  # Start after generation steps
            urls = []
            failed_weeks = []
            term_num = re.search(r'\d+', self.term).group(0) if re.search(r'\d+', self.term) else "Unknown"
            for week, _, _, replacements in results:
                if self._cancelled:
                    logger.info("Worker cancelled during upload loop")
                    break
                current_step += 1
                self.progress.emit(current_step, total_steps, f"Uploading plan for Week {week}")
                # Ensure grade number is numeric if possible for naming
                grade_display = self.grade_num
                m = re.search(r'\d+', str(grade_display))
                if m:
                    grade_display = m.group(0)
                new_name = f"Lesson Plan 2025-26 G.{grade_display} MATH - T{term_num} W{week}"
                logger.debug(f"Constructed file name: {new_name}")
                try:
                    new_doc_id = duplicate_template(self.creds, LessonPlannerApp.TEMPLATE_DOC_ID, new_name)
                    replace_placeholders(self.creds, new_doc_id, replacements)
                    urls.append(f"https://docs.google.com/document/d/{new_doc_id}/edit")
                    logger.info(f"Successfully uploaded plan for Week {week}")
                except Exception as e:
                    logger.error(f"Failed to upload plan for Week {week}: {e}")
                    failed_weeks.append(week)
            self.upload_result.emit(urls, failed_weeks)
            self.task_complete.emit("upload")
        except Exception as e:
            logger.error(f"Worker error during upload: {e}")
            self.error.emit(str(e))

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
                            # if any subtopics in this chapter are selected, record the main topic and subtopics
                            main_topics.append(chapter_item.text(0))
                            subtopics.extend(chapter_subtopics)
                            # ensure grade corresponds to the grade that contains the selected subtopics
                            try:
                                grade = grade_item.text(0)
                                grade_num = re.search(r'\d+', grade).group(0) if re.search(r'\d+', grade) else "Unknown"
                            except Exception:
                                grade = grade or None
                            logger.debug(f"Detected grade from selection: {grade} ({grade_num})")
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
        total_steps = num_plans * (2 if not show_preview else 1)  # 2 steps per week if uploading, 1 if preview
        self.progress_dialog = QProgressDialog("Starting lesson plan generation...", "Cancel", 0, total_steps, self)
        self.progress_dialog.setWindowModality(Qt.WindowModal)
        self.progress_dialog.setMinimumDuration(0)  # Show immediately
        self.worker = Worker(grade, grade_num, term, weeks, subtopics, main_topics, num_days, show_preview)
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
            'preview': self.previewCheckBox.isChecked(),
            # Default to upload selected so users get Google Docs by default
            'upload': True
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

        # Build layouts
        outer.addWidget(title)
        outer.addWidget(upload_cb)
        right_v.addWidget(status)
        right_v.addWidget(progress)
        outer.addLayout(right_v)
        outer.addWidget(cancel_btn)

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
            item._widget_refs = {'title': title, 'upload_cb': upload_cb, 'status': status, 'progress': progress, 'cancel_btn': cancel_btn}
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
        self.worker = Worker(job['grade'], job['grade_num'], job['term'], job['weeks'], job['subtopics'], job['main_topics'], job['num_days'], job['preview'], creds)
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
        # If preview is on, append to outputText for immediate viewing
        # Use the job's preview flag: preview behaviour is handled by Worker and show previews when requested
        # Use the job's preview flag: preview behaviour is handled by Worker and show previews when requested
        # Determine the job that just finished (self._queue_index)
        job_idx = self._queue_index
        job = None
        try:
            job = self.queue[job_idx]
        except Exception:
            job = None
        preview = job.get('preview') if job else self.previewCheckBox.isChecked()
        # If that job had preview True, Worker will have emitted results and not uploaded.
        if preview:
            preview_text = ""
            for week, main_topic, output_text, _ in results:
                preview_text += f"=== Queued Job Result - Week {week} ===\n{output_text}\n\n"
            current = self.outputText.toPlainText()
            self.outputText.setPlainText(current + "\n" + preview_text if current else preview_text)
        # save queued run results for later reference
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

    def _on_item_upload_toggled(self, job, state):
        """Handler for per-item upload checkbox state changes."""
        try:
            job['upload'] = bool(state)
            logger.debug(f"Per-item upload toggled: {job.get('term')} upload={job['upload']}")
            # update saved queue
            self.save_queue()
        except Exception as e:
            logger.error(f"Failed to toggle per-item upload: {e}")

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
                    'preview': job.get('preview', False),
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
        # Progress dialog closes via task_complete signal

    def handle_error(self, error_message):
        logger.error(f"Task failed: {error_message}")
        self.statusbar.showMessage("Task failed!", 5000)
        QMessageBox.critical(self, "Task Failed", f"An error occurred: {error_message}")

    def handle_task_complete(self, task_type):
        if task_type == "upload" or (task_type == "generation" and self.previewCheckBox.isChecked()):
            if self.progress_dialog is not None:
                self.progress_dialog.close()
                self.progress_dialog = None
        if task_type == "generation" and not self.previewCheckBox.isChecked():
            self.upload_flow()

    def upload_flow(self):
        logger.debug("Starting upload flow")
        if not self.latest_results:
            logger.warning("No lesson plans available for upload")
            QMessageBox.warning(self, "No Plans", "Generate lesson plans first.")
            return
        if self.previewCheckBox.isChecked():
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
            total_steps = len(self.weeks) * 2  # Total steps for generation + upload
            if not self.progress_dialog:  # Reuse or create new dialog
                self.progress_dialog = QProgressDialog("Starting upload to Google Docs...", "Cancel", len(self.weeks), total_steps, self)
                self.progress_dialog.setWindowModality(Qt.WindowModal)
                self.progress_dialog.setMinimumDuration(0)
            self.worker = Worker(self.grade, self.grade_num, self.term, self.weeks, self.subtopics, self.main_topics, 4, self.previewCheckBox.isChecked(), creds)
            self.worker.progress.connect(self.update_progress)
            self.worker.upload_result.connect(self.handle_upload_result)
            self.worker.error.connect(self.handle_error)
            self.worker.task_complete.connect(self.handle_task_complete)
            self.worker.upload(self.latest_results)
        except Exception as e:
            logger.error(f"Upload initialization failed: {e}")
            self.statusbar.showMessage("Upload failed!", 5000)
            QMessageBox.critical(self, "Upload Failed", f"An error occurred: {e}")

    def handle_upload_result(self, urls, failed_weeks):
        if self.progress_dialog is not None:
            self.progress_dialog.close()
            self.progress_dialog = None
        self.statusbar.showMessage("Upload completed!", 5000)
        message = f"Uploaded {len(urls)} documents to Google Docs:\n{'\n'.join(urls)}"
        if failed_weeks:
            message += f"\nFailed to upload for Week(s): {', '.join(map(str, failed_weeks))}"
        QMessageBox.information(self, "Upload Result", message)
        logger.info(f"Upload completed, document URLs: {urls}, Failed weeks: {failed_weeks}")
import logging
import re
import json
import os
from ollama_client import call_ollama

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

def load_config(filename="config.json"):
    logger.debug(f"Attempting to load config from {filename}")
    try:
        if not os.path.exists(filename):
            logger.error(f"Config file {filename} not found")
            raise FileNotFoundError(f"{filename} not found")
        with open(filename, "r", encoding="utf-8") as f:
            config = json.load(f)
            logger.info(f"Successfully loaded config from {filename}")
            return config
    except Exception as e:
        logger.error(f"Error loading config: {e}")
        return {"ollama_model": "Lazysniper/HorizaEdu:latest", "ollama_api_url": "http://localhost:11434/api/generate", "ollama_timeout": 60}

def build_prompt(grade, week, term, topic, subtopics, days):
    logger.debug(f"Building prompt for grade: {grade}, week: {week}, term: {term}, topic: {topic}, days: {days}")
    day_map = {}
    for i, sub in enumerate(subtopics[:days]):
        day_map[f"Day {i+1}"] = sub
    for i in range(len(subtopics), days):
        day_map[f"Day {i+1}"] = "Review / Practice / Assessment"
    days_text = "\n".join([f"{d}: {s}" for d, s in day_map.items()])
    prompt = f"""Create a {days}-day lesson plan for Grade {grade}, Week {week}, Term {term}.
Main Topic: {topic}

Subtopics mapped to days:
{days_text}

Use Cambridge Lower Secondary Maths Stage 8 as the reference.

Output in sections with these headings exactly (use these headings so they can be parsed):
TermNumber:
WeekNumber:
Main Topic:
Grade:
ELOs:
Vocabulary:
Day 1:
Day 2:
Day 3:
... up to the number of days requested.

For each Day section include: Subtopic, Intro, Steps, Questions, Board Work, Groups, Practice, Review, Assessment.
Remove empty lines (single newline only between headings and content) so the final text can be pasted into Google Docs easily.
"""
    logger.debug("Prompt built successfully")
    return prompt

def parse_output_to_dict(output, term, week, main_topic, num_days, grade_num):
    logger.debug("Parsing Ollama output to replacements dictionary")
    replacements = {}
    try:
        text = output.replace('\r\n', '\n').strip()
        # Add user inputs directly
        replacements['{{TermNumber}}'] = term
        replacements['{{WeekNumber}}'] = week
        replacements['{{Main Topic}}'] = main_topic
        replacements['{{Grade}}'] = grade_num
        logger.debug(f"Added user inputs: TermNumber={term}, WeekNumber={week}, Main Topic={main_topic}, Grade={grade_num}")
        # Parse AI-generated content
        m = re.search(r"ELOs:\s*(.*?)\n(?=Vocabulary:|Day 1:|$)", text, re.S)
        if m:
            replacements['{{ELOs}}'] = m.group(1).strip()
            logger.debug("Parsed ELOs")
        m = re.search(r"Vocabulary:\s*(.*?)\n(?=Day 1:|$)", text, re.S)
        if m:
            replacements['{{Vocabulary}}'] = m.group(1).strip()
            logger.debug("Parsed Vocabulary")
        for i in range(1, num_days + 1):
            pattern = rf"Day {i}:\s*(.*?)(?=\nDay {i+1}:|\Z)"
            m = re.search(pattern, text, re.S)
            if m:
                replacements[f'{{Day{i}Procedure}}'] = m.group(1).strip()
                logger.debug(f"Parsed Day {i} procedure")
        logger.info(f"Output parsed successfully with {len(replacements)} replacements")
        return replacements
    except Exception as e:
        logger.error(f"Error parsing output: {e}")
        return {
            '{{TermNumber}}': term,
            '{{WeekNumber}}': week,
            '{{Main Topic}}': main_topic,
            '{{Grade}}': grade_num,
            '{{ELOs}}': "Demonstrate understanding of key concepts.",
            '{{Vocabulary}}': "term1, term2"
        }

class LessonPlanner:
    def __init__(self, model_name=None):
        logger.debug(f"Initializing LessonPlanner with model: {model_name}")
        config = load_config()
        self.model = model_name or config.get("ollama_model", "Lazysniper/HorizaEdu:latest")
        logger.info(f"LessonPlanner initialized with model: {self.model}")

    def create_plan(self, grade, week, term, main_topic, subtopics, num_days=4, grade_num="Unknown"):
        logger.debug(f"Creating lesson plan for {num_days} days")
        try:
            prompt = build_prompt(grade, week, term, main_topic, subtopics, num_days)
            output = call_ollama(self.model, prompt, days=num_days)
            replacements = parse_output_to_dict(output, term, week, main_topic, num_days, grade_num)
            logger.info("Lesson plan created successfully")
            return output, replacements
        except Exception as e:
            logger.error(f"Error creating lesson plan: {e}")
            raise
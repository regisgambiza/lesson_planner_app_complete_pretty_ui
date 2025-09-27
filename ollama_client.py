import logging
import requests
import json
import re
import os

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

def extract_json(raw_text):
    logger.debug(f"Extracting JSON from raw text: {raw_text[:200]}...")
    if not isinstance(raw_text, str) or not raw_text.strip():
        logger.warning("Model output is empty or not a string")
        return None
    raw_text = raw_text.strip()
    # Handle streaming responses wrapped in {"response": "..."}
    try:
        api_data = json.loads(raw_text)
        if isinstance(api_data, dict) and "response" in api_data:
            raw_text = api_data["response"]
            logger.debug(f"Extracted 'response' field: {raw_text[:200]}...")
    except json.JSONDecodeError:
        logger.debug("Raw text is not a JSON object, treating as direct output")
    if not raw_text.strip():
        logger.warning("Extracted response is empty")
        return None
    # Strip markdown fences
    if raw_text.startswith("```json"):
        raw_text = raw_text[7:]
    if raw_text.endswith("```"):
        raw_text = raw_text[:-3]
    raw_text = raw_text.strip()
    # Try direct JSON first
    try:
        return json.loads(raw_text)
    except json.JSONDecodeError:
        logger.debug("Direct JSON parsing failed, attempting regex extraction")
    # Regex fallback: extract first {...} or [...] block
    match = re.search(r'(\{[\s\S]*\}|\[[\s\S]*\])', raw_text)
    if match:
        candidate = match.group(1)
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            try:
                fixed = candidate.replace("'", '"').replace("None", "null")
                return json.loads(fixed)
            except json.JSONDecodeError as e:
                logger.warning(f"Failed to parse JSON candidate: {e}")
    logger.warning("All JSON extraction attempts failed")
    return None

def call_ollama(model=None, prompt=None, timeout=60, days=4):
    logger.debug(f"Calling Ollama with model: {model}, timeout: {timeout}, days: {days}")
    config = load_config()
    model = model or config.get("ollama_model", "Lazysniper/HorizaEdu:latest")
    api_url = config.get("ollama_api_url", "http://localhost:11434/api/generate")
    timeout = timeout or config.get("ollama_timeout", 60)
    try:
        response = requests.post(api_url, json={"model": model, "prompt": prompt}, timeout=timeout)
        response.raise_for_status()
        raw_response = response.text
        logger.debug(f"Ollama API raw response: {raw_response[:200]}...")
        # Handle streaming or multi-line responses
        try:
            lines = raw_response.strip().split("\n")
            full_response = ""
            for line in lines:
                try:
                    data = json.loads(line)
                    if "response" in data:
                        full_response += data["response"]
                except json.JSONDecodeError:
                    continue
            content = full_response or raw_response
            logger.info("Ollama response received successfully")
            return content
        except Exception as e:
            logger.debug(f"Failed to parse streaming response: {e}, returning raw response")
            return raw_response
    except requests.RequestException as e:
        logger.error(f"Ollama API call failed for model {model}: {e}")
        # Return stub response in the expected lesson plan format
        stub = "ELOs:\n- Demonstrate understanding of key concepts.\nVocabulary:\n- term1, term2\n"
        for i in range(1, days + 1):
            stub += f"Day {i}: Example subtopic\nSubtopic: Sample\nIntro: Brief intro.\nSteps: Step 1; Step 2.\nQuestions: Q1; Q2.\nBoard Work: Example.\nGroups: Pair work.\nPractice: Exercise.\nReview: Quick recap.\nAssessment: Mini quiz.\n\n"
        logger.warning("Returning stub response due to Ollama failure")
        return stub
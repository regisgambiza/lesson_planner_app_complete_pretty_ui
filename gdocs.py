import logging
import os
import json
from googleapiclient.discovery import build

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

def duplicate_template(creds, template_id, new_name="Lesson Plan Copy - AI"):
    logger.debug(f"Duplicating template with ID: {template_id}, new name: {new_name}")
    try:
        drive_service = build("drive", "v3", credentials=creds)
        file = drive_service.files().copy(fileId=template_id, body={"name": new_name}).execute()
        new_doc_id = file.get("id")
        logger.info(f"Successfully duplicated template, new doc ID: {new_doc_id}")
        return new_doc_id
    except Exception as e:
        logger.error(f"Failed to duplicate template: {e}")
        raise Exception(f"Failed to duplicate template: {e}")

def replace_placeholders(creds, doc_id, replacements):
    logger.debug(f"Replacing placeholders in document ID: {doc_id}")
    try:
        docs_service = build("docs", "v1", credentials=creds)
        requests = [{"replaceAllText": {"containsText": {"text": k, "matchCase": True}, "replaceText": v}} for k, v in replacements.items()]
        if requests:
            docs_service.documents().batchUpdate(documentId=doc_id, body={"requests": requests}).execute()
            logger.info(f"Successfully replaced placeholders in document ID: {doc_id}")
        else:
            logger.warning("No replacements to process")
    except Exception as e:
        logger.error(f"Failed to replace placeholders: {e}")
        raise Exception(f"Failed to replace placeholders: {e}")
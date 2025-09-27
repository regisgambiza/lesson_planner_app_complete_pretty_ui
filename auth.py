import logging
import os
import json
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials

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

SCOPES = ["https://www.googleapis.com/auth/drive", "https://www.googleapis.com/auth/documents"]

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

def google_login(credentials_path="credentials.json", token_path="token.json"):
    logger.debug(f"Attempting Google authentication with credentials file: {credentials_path}, token file: {token_path}")
    creds = None
    try:
        # Check if token.json exists and load credentials
        if os.path.exists(token_path):
            logger.debug(f"Found existing token file: {token_path}")
            creds = Credentials.from_authorized_user_file(token_path, SCOPES)
            logger.debug("Loaded credentials from token.json")
        
        # If no valid credentials, or token is invalid, run OAuth flow
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                logger.debug("Refreshing expired token")
                creds.refresh(Request())
            else:
                logger.debug("No valid token found, initiating OAuth flow")
                if not os.path.exists(credentials_path):
                    logger.error(f"Credentials file {credentials_path} not found")
                    raise FileNotFoundError(f"Credentials file {credentials_path} not found. Ensure it's in the project directory.")
                flow = InstalledAppFlow.from_client_secrets_file(credentials_path, SCOPES)
                creds = flow.run_local_server(port=0)
                logger.debug("OAuth flow completed, saving token")
                # Save the credentials for future use
                with open(token_path, 'w', encoding='utf-8') as token_file:
                    token_file.write(creds.to_json())
                logger.info(f"Saved new token to {token_path}")
        
        logger.info("Google authentication successful")
        return creds
    except Exception as e:
        logger.error(f"Authentication failed: {e}")
        raise Exception(f"Authentication failed: {e}")
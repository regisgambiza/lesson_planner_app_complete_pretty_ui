import logging
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
import os.path
import json

logger = logging.getLogger(__name__)

def google_login():
    logger.debug("Starting Google login process")
    SCOPES = [
        'https://www.googleapis.com/auth/documents',
        'https://www.googleapis.com/auth/drive'
    ]
    creds = None
    try:
        # Load existing credentials
        if os.path.exists('token.json'):
            logger.debug("Loading credentials from token.json")
            creds = Credentials.from_authorized_user_file('token.json', SCOPES)

            # 🔍 Check if scopes are missing
            if not creds or not creds.valid or not set(SCOPES).issubset(set(creds.scopes or [])):
                logger.warning("Token scopes missing or invalid, forcing new login")
                creds = None

        # Refresh or re-authenticate if needed
        if not creds or not creds.valid:
            logger.debug("Credentials invalid or not found, refreshing or re-authenticating")
            if creds and creds.expired and creds.refresh_token:
                logger.debug("Refreshing expired credentials")
                creds.refresh(Request())
            else:
                logger.debug("Running OAuth flow for new credentials")
                flow = InstalledAppFlow.from_client_secrets_file('credentials.json', SCOPES)
                creds = flow.run_local_server(port=0)

            # Save new credentials
            logger.debug(f"Saving credentials to token.json with scopes: {creds.scopes}")
            with open('token.json', 'w') as token:
                token.write(creds.to_json())

        logger.info(f"Google login successful, credentials obtained with scopes: {creds.scopes}")
        return creds
    except Exception as e:
        logger.error(f"Failed to authenticate with Google: {e}")
        raise

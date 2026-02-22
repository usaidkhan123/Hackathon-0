"""
gmail_mcp_server.py - MCP Server for Gmail Send Operations

RESPONSIBILITIES:
- Exposes send_email and reply_to_email as MCP tools
- Authenticates with Gmail API using gmail.send scope
- Uses separate token (token_send.pickle) from the read-only watcher

BOUNDARIES (must NOT do):
- Read or scan emails (that's gmail_watcher's job)
- Make decisions about what to send (orchestrator + human approval handles that)
- Modify task or approval files

DESIGN:
- Runs as stdio MCP server, managed by Claude Code
- Separate OAuth token with send-only scope
- All operations logged for audit
"""

import os
import sys
import pickle
import base64
import logging
from pathlib import Path
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime

from mcp.server.fastmcp import FastMCP
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from googleapiclient.discovery import build

# ─────────────────────────────────────────────────────────────
# Configuration
# ─────────────────────────────────────────────────────────────

PROJECT_ROOT = Path(__file__).parent
TOKEN_PATH = PROJECT_ROOT / "token_send.pickle"
CREDENTIALS_PATH = PROJECT_ROOT / "credentials.json"
LOG_PATH = PROJECT_ROOT / "AI_Employee_Vault" / "Logs"

SCOPES = ['https://www.googleapis.com/auth/gmail.send']

# ─────────────────────────────────────────────────────────────
# Logging
# ─────────────────────────────────────────────────────────────

LOG_PATH.mkdir(parents=True, exist_ok=True)
log_file = LOG_PATH / f"gmail_mcp_{datetime.now().strftime('%Y%m%d')}.log"

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s | %(levelname)s | GMAIL_MCP | %(message)s',
    handlers=[
        logging.FileHandler(log_file),
        logging.StreamHandler(sys.stderr)
    ]
)
logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────────────────────
# Gmail Service
# ─────────────────────────────────────────────────────────────

def get_gmail_service():
    """Authenticate and return Gmail API service with send scope."""
    creds = None

    if TOKEN_PATH.exists():
        try:
            with open(TOKEN_PATH, 'rb') as token:
                creds = pickle.load(token)
        except Exception as e:
            logger.warning(f"Could not load send token: {e}")

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
                logger.info("Refreshed send token")
            except Exception as e:
                logger.error(f"Token refresh failed: {e}")
                creds = None

        if not creds:
            if not CREDENTIALS_PATH.exists():
                raise FileNotFoundError(
                    f"credentials.json not found at {CREDENTIALS_PATH}. "
                    "Download OAuth credentials from Google Cloud Console."
                )
            flow = InstalledAppFlow.from_client_secrets_file(
                str(CREDENTIALS_PATH), SCOPES
            )
            creds = flow.run_local_server(port=0)
            logger.info("Completed OAuth authorization for send scope")

        with open(TOKEN_PATH, 'wb') as token:
            pickle.dump(creds, token)

    return build('gmail', 'v1', credentials=creds)


# Lazy-initialized service
_service = None

def _get_service():
    global _service
    if _service is None:
        _service = get_gmail_service()
    return _service

# ─────────────────────────────────────────────────────────────
# MCP Server
# ─────────────────────────────────────────────────────────────

mcp = FastMCP("gmail-send")


@mcp.tool()
def send_email(to: str, subject: str, body: str) -> str:
    """Send a new email via Gmail.

    Args:
        to: Recipient email address
        subject: Email subject line
        body: Plain text email body
    """
    try:
        service = _get_service()

        message = MIMEText(body)
        message['to'] = to
        message['subject'] = subject

        raw = base64.urlsafe_b64encode(message.as_bytes()).decode('utf-8')
        sent = service.users().messages().send(
            userId='me',
            body={'raw': raw}
        ).execute()

        msg_id = sent.get('id', 'unknown')
        logger.info(f"Email sent | to={to} | subject={subject} | id={msg_id}")

        return f"Email sent successfully to {to}. Message ID: {msg_id}"

    except Exception as e:
        logger.error(f"Failed to send email | to={to} | error={e}")
        return f"Failed to send email: {str(e)}"


@mcp.tool()
def reply_to_email(to: str, subject: str, body: str, thread_id: str) -> str:
    """Reply to an existing email thread via Gmail.

    Args:
        to: Recipient email address
        subject: Email subject line (typically 'Re: ...')
        body: Plain text reply body
        thread_id: Gmail thread ID to reply in
    """
    try:
        service = _get_service()

        message = MIMEText(body)
        message['to'] = to
        message['subject'] = subject
        message['In-Reply-To'] = thread_id
        message['References'] = thread_id

        raw = base64.urlsafe_b64encode(message.as_bytes()).decode('utf-8')
        sent = service.users().messages().send(
            userId='me',
            body={'raw': raw, 'threadId': thread_id}
        ).execute()

        msg_id = sent.get('id', 'unknown')
        logger.info(
            f"Reply sent | to={to} | subject={subject} | "
            f"thread={thread_id} | id={msg_id}"
        )

        return f"Reply sent successfully to {to} in thread {thread_id}. Message ID: {msg_id}"

    except Exception as e:
        logger.error(f"Failed to send reply | to={to} | thread={thread_id} | error={e}")
        return f"Failed to send reply: {str(e)}"


if __name__ == "__main__":
    logger.info("Gmail MCP server starting (stdio transport)")
    mcp.run(transport="stdio")

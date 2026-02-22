"""
gmail_watcher.py - Individual Watcher / Sense Component

RESPONSIBILITIES:
- Acts as a "sense" organ for Gmail
- Connects to Gmail via OAuth (secure, no password storage)
- Periodically checks for new/important emails
- Creates structured Markdown task files in Needs_Action folder
- Tracks processed emails to avoid duplicates

BOUNDARIES (must NOT do):
- Send, reply to, or modify emails
- Create approval requests
- Execute actions
- Perform reasoning or planning
- Trigger other components directly

DESIGN:
- Runs as long-lived process supervised by main_watcher.py
- Uses Google Gmail API with OAuth2 credentials
- Writes neutral, factual summaries (no interpretation)
- File-based output for downstream processing
"""

import os
import sys
import time
import json
import logging
import pickle
import base64
import email
from pathlib import Path
from datetime import datetime
from typing import Optional, List, Dict, Set
from dataclasses import dataclass
from email.utils import parsedate_to_datetime

# Google API imports
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError


# Configuration
VAULT_PATH = Path(__file__).parent / "AI_Employee_Vault"
NEEDS_ACTION_PATH = VAULT_PATH / "Needs_Action"
GMAIL_INBOX_PATH = VAULT_PATH / "Gmail" / "Inbox"
LOG_PATH = VAULT_PATH / "Logs"
STATE_PATH = VAULT_PATH / ".state"

CHECK_INTERVAL = 120  # seconds between Gmail checks
SCOPES = ['https://www.googleapis.com/auth/gmail.readonly']  # READ-ONLY scope

# State file for tracking processed emails
PROCESSED_IDS_FILE = STATE_PATH / "processed_email_ids.json"


def _audit_log(action: str, details: str):
    """Write to unified audit log shared across all components."""
    audit_file = LOG_PATH / "audit.log"
    timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    with open(audit_file, 'a', encoding='utf-8') as f:
        f.write(f"[{timestamp}] GMAIL | {action} | {details}\n")


@dataclass
class EmailData:
    """Structured email data for task file creation."""
    id: str
    thread_id: str
    sender: str
    recipient: str
    subject: str
    date: str
    snippet: str
    body_text: str
    labels: List[str]
    is_unread: bool
    has_attachments: bool


class GmailWatcher:
    """
    Gmail sensing component that detects incoming emails.

    This class ONLY reads emails and creates task files. It does not:
    - Send, reply, or modify emails
    - Make decisions about email importance (reports neutrally)
    - Trigger approvals or actions
    - Communicate with other components directly
    """

    def __init__(self, credentials_path: str = "credentials.json"):
        self.credentials_path = Path(credentials_path)
        self.token_path = Path("token.pickle")
        self.service = None
        self.processed_ids: Set[str] = set()
        self.running = True

        self.setup_logging()
        self.setup_directories()
        self.load_processed_ids()

    def setup_logging(self):
        """Configure logging for Gmail watcher events."""
        LOG_PATH.mkdir(parents=True, exist_ok=True)
        log_file = LOG_PATH / f"gmail_watcher_{datetime.now().strftime('%Y%m%d')}.log"

        logging.basicConfig(
            level=logging.INFO,
            format='%(asctime)s | %(levelname)s | GMAIL_WATCHER | %(message)s',
            handlers=[
                logging.FileHandler(log_file),
                logging.StreamHandler(sys.stdout)
            ]
        )
        self.logger = logging.getLogger(__name__)

    def setup_directories(self):
        """Ensure required directories exist."""
        NEEDS_ACTION_PATH.mkdir(parents=True, exist_ok=True)
        GMAIL_INBOX_PATH.mkdir(parents=True, exist_ok=True)
        STATE_PATH.mkdir(parents=True, exist_ok=True)

    def load_processed_ids(self):
        """Load previously processed email IDs from state file."""
        if PROCESSED_IDS_FILE.exists():
            try:
                with open(PROCESSED_IDS_FILE, 'r') as f:
                    self.processed_ids = set(json.load(f))
                self.logger.info(f"Loaded {len(self.processed_ids)} processed email IDs")
            except Exception as e:
                self.logger.warning(f"Could not load processed IDs: {e}")
                self.processed_ids = set()

    def save_processed_ids(self):
        """Save processed email IDs to state file."""
        try:
            with open(PROCESSED_IDS_FILE, 'w') as f:
                json.dump(list(self.processed_ids), f)
        except Exception as e:
            self.logger.error(f"Could not save processed IDs: {e}")

    def authenticate(self) -> bool:
        """
        Authenticate with Gmail API using OAuth2.

        SECURITY:
        - Uses OAuth2 (no password storage)
        - Requests READ-ONLY scope
        - Token stored locally in pickle file
        - First run requires browser-based authorization
        """
        creds = None

        # Load existing token
        if self.token_path.exists():
            try:
                with open(self.token_path, 'rb') as token:
                    creds = pickle.load(token)
            except Exception as e:
                self.logger.warning(f"Could not load token: {e}")

        # Refresh or create new credentials
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                try:
                    creds.refresh(Request())
                    self.logger.info("Refreshed OAuth token")
                except Exception as e:
                    self.logger.error(f"Token refresh failed: {e}")
                    creds = None

            if not creds:
                if not self.credentials_path.exists():
                    self.logger.error(
                        f"Credentials file not found: {self.credentials_path}\n"
                        "Please download OAuth credentials from Google Cloud Console"
                    )
                    return False

                try:
                    flow = InstalledAppFlow.from_client_secrets_file(
                        str(self.credentials_path), SCOPES
                    )
                    creds = flow.run_local_server(port=0)
                    self.logger.info("Completed OAuth authorization flow")
                except Exception as e:
                    self.logger.error(f"OAuth flow failed: {e}")
                    return False

            # Save token for next run
            with open(self.token_path, 'wb') as token:
                pickle.dump(creds, token)

        # Build Gmail service
        try:
            self.service = build('gmail', 'v1', credentials=creds)
            self.logger.info("Gmail API service initialized successfully")
            return True
        except Exception as e:
            self.logger.error(f"Failed to build Gmail service: {e}")
            return False

    def check_for_new_emails(self) -> List[Dict]:
        """
        Check for new/unread emails.

        Returns list of message metadata for unprocessed emails.
        """
        if not self.service:
            self.logger.error("Gmail service not initialized")
            return []

        try:
            # Query for unread emails (can be customized)
            results = self.service.users().messages().list(
                userId='me',
                q='is:unread',
                maxResults=20
            ).execute()

            messages = results.get('messages', [])

            # Filter out already processed
            new_messages = [
                m for m in messages
                if m['id'] not in self.processed_ids
            ]

            if new_messages:
                self.logger.info(f"Found {len(new_messages)} new unread emails")

            return new_messages

        except HttpError as e:
            self.logger.error(f"Gmail API error: {e}")
            return []
        except Exception as e:
            self.logger.error(f"Error checking emails: {e}")
            return []

    def fetch_email_details(self, message_id: str) -> Optional[EmailData]:
        """Fetch full email details for a message ID."""
        try:
            msg = self.service.users().messages().get(
                userId='me',
                id=message_id,
                format='full'
            ).execute()

            # Extract headers
            headers = {}
            for header in msg['payload'].get('headers', []):
                headers[header['name'].lower()] = header['value']

            # Extract body
            body_text = self._extract_body(msg['payload'])

            # Check for attachments
            has_attachments = self._has_attachments(msg['payload'])

            return EmailData(
                id=msg['id'],
                thread_id=msg['threadId'],
                sender=headers.get('from', 'Unknown'),
                recipient=headers.get('to', 'Unknown'),
                subject=headers.get('subject', 'No Subject'),
                date=headers.get('date', datetime.now().isoformat()),
                snippet=msg.get('snippet', ''),
                body_text=body_text,
                labels=msg.get('labelIds', []),
                is_unread='UNREAD' in msg.get('labelIds', []),
                has_attachments=has_attachments
            )

        except Exception as e:
            self.logger.error(f"Error fetching email {message_id}: {e}")
            return None

    def _extract_body(self, payload: Dict) -> str:
        """Extract plain text body from email payload."""
        body = ""

        if 'body' in payload and payload['body'].get('data'):
            body = base64.urlsafe_b64decode(
                payload['body']['data']
            ).decode('utf-8', errors='replace')

        elif 'parts' in payload:
            for part in payload['parts']:
                if part['mimeType'] == 'text/plain':
                    if 'data' in part.get('body', {}):
                        body = base64.urlsafe_b64decode(
                            part['body']['data']
                        ).decode('utf-8', errors='replace')
                        break
                elif 'parts' in part:
                    body = self._extract_body(part)
                    if body:
                        break

        return body[:5000]  # Limit body length

    def _has_attachments(self, payload: Dict) -> bool:
        """Check if email has attachments."""
        if 'parts' in payload:
            for part in payload['parts']:
                if part.get('filename'):
                    return True
        return False

    def create_task_file(self, email_data: EmailData) -> Path:
        """
        Create a structured Markdown task file for an email.

        The file contains:
        - YAML frontmatter with metadata
        - Neutral summary (no interpretation)
        - Full content for downstream processing
        - Suggested actions (as checklist, not decisions)
        """
        # Generate filename with timestamp for uniqueness
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        safe_subject = "".join(
            c if c.isalnum() or c in ' -_' else '_'
            for c in email_data.subject[:50]
        ).strip()
        filename = f"EMAIL_{timestamp}_{email_data.id[:8]}.md"

        # Determine priority hint based on labels (neutral observation)
        priority = "normal"
        if 'IMPORTANT' in email_data.labels:
            priority = "high"
        if 'STARRED' in email_data.labels:
            priority = "high"

        # Build task file content
        content = f'''---
type: email
source: gmail_watcher
id: {email_data.id}
thread_id: {email_data.thread_id}
status: pending
created: {datetime.now().isoformat()}
---

# Email Task

## Metadata

| Field | Value |
|-------|-------|
| From | {email_data.sender} |
| To | {email_data.recipient} |
| Subject | {email_data.subject} |
| Received | {email_data.date} |
| Has Attachments | {email_data.has_attachments} |
| Labels | {', '.join(email_data.labels)} |
| Priority Hint | {priority} |

## Summary

{email_data.snippet}

## Full Content

```
{email_data.body_text}
```

## Suggested Actions

- [ ] Review email content
- [ ] Determine if response needed
- [ ] Draft response (if applicable)
- [ ] Forward to relevant party (if applicable)
- [ ] Archive after processing

---
*Generated by gmail_watcher.py - This file requires human/AI review*
'''

        # Write file to Gmail/Inbox/ (organized) and Needs_Action/ (for orchestrator)
        gmail_path = GMAIL_INBOX_PATH / filename
        gmail_path.write_text(content, encoding='utf-8')

        # Also write to Needs_Action for orchestrator processing
        action_path = NEEDS_ACTION_PATH / filename
        action_path.write_text(content, encoding='utf-8')

        self.logger.info(f"Created task file: {filename} → Gmail/Inbox/ + Needs_Action/")
        _audit_log("EMAIL_DETECTED", f"file={filename}")
        return gmail_path

    def process_new_emails(self):
        """Main processing loop for new emails."""
        new_messages = self.check_for_new_emails()

        for msg in new_messages:
            email_data = self.fetch_email_details(msg['id'])

            if email_data:
                self.create_task_file(email_data)
                self.processed_ids.add(msg['id'])

        # Persist state
        if new_messages:
            self.save_processed_ids()

    def run(self):
        """Main watcher loop."""
        self.logger.info("=" * 60)
        self.logger.info("Gmail Watcher starting...")
        self.logger.info(f"Check interval: {CHECK_INTERVAL}s")
        self.logger.info(f"Output path: {NEEDS_ACTION_PATH}")
        self.logger.info("=" * 60)

        # Authenticate
        if not self.authenticate():
            self.logger.error("Authentication failed. Exiting.")
            sys.exit(1)

        # Main loop
        while self.running:
            try:
                self.process_new_emails()
                time.sleep(CHECK_INTERVAL)

            except KeyboardInterrupt:
                self.logger.info("Received interrupt signal. Shutting down...")
                self.running = False

            except Exception as e:
                self.logger.error(f"Error in main loop: {e}")
                time.sleep(CHECK_INTERVAL)

        self.logger.info("Gmail Watcher stopped.")


def main():
    watcher = GmailWatcher()
    watcher.run()


if __name__ == "__main__":
    main()

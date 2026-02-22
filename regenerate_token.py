"""
regenerate_token.py - One-time OAuth Authorization for Gmail Send Scope

Run this script once to authorize the Gmail send scope.
It opens a browser for Google OAuth and saves token_send.pickle.

Usage:
    python regenerate_token.py

This is separate from the read-only token used by gmail_watcher.py.
"""

import pickle
from pathlib import Path
from google_auth_oauthlib.flow import InstalledAppFlow

PROJECT_ROOT = Path(__file__).parent
TOKEN_PATH = PROJECT_ROOT / "token_send.pickle"
CREDENTIALS_PATH = PROJECT_ROOT / "credentials.json"

SCOPES = ['https://www.googleapis.com/auth/gmail.send']


def main():
    if not CREDENTIALS_PATH.exists():
        print(f"ERROR: {CREDENTIALS_PATH} not found.")
        print("Download OAuth credentials from Google Cloud Console first.")
        return

    print("Opening browser for Gmail send scope authorization...")
    print(f"Scope: {SCOPES[0]}")
    print()

    flow = InstalledAppFlow.from_client_secrets_file(
        str(CREDENTIALS_PATH), SCOPES
    )
    creds = flow.run_local_server(port=0)

    with open(TOKEN_PATH, 'wb') as token:
        pickle.dump(creds, token)

    print()
    print(f"Token saved to: {TOKEN_PATH}")
    print("Gmail send scope authorized successfully.")


if __name__ == "__main__":
    main()

"""
facebook_setup.py - Interactive Facebook Graph API Setup

Guides the user through:
1. Creating a Facebook Page (if needed)
2. Creating a Facebook App at developers.facebook.com
3. Getting a Page Access Token
4. Saving credentials to facebook_config.json
5. Testing the connection
"""

import json
import sys
import os
import webbrowser
from pathlib import Path

try:
    import requests
except ImportError:
    print("Installing requests...")
    os.system(f"{sys.executable} -m pip install requests")
    import requests

CONFIG_PATH = Path(__file__).parent / "facebook_config.json"


def load_config() -> dict:
    if CONFIG_PATH.exists():
        return json.loads(CONFIG_PATH.read_text(encoding='utf-8'))
    return {}


def save_config(config: dict):
    CONFIG_PATH.write_text(json.dumps(config, indent=2), encoding='utf-8')
    print(f"\n[OK] Config saved to: {CONFIG_PATH}")


def test_token(page_id: str, access_token: str) -> bool:
    """Test if the token works by fetching page info."""
    try:
        url = f"https://graph.facebook.com/v21.0/{page_id}"
        params = {"access_token": access_token, "fields": "name,id"}
        response = requests.get(url, params=params, timeout=10)
        result = response.json()

        if 'name' in result:
            print(f"\n[OK] Connected to Facebook Page: '{result['name']}' (ID: {result['id']})")
            return True
        else:
            error = result.get('error', {})
            print(f"\n[FAIL] API Error: {error.get('message', result)}")
            return False
    except Exception as e:
        print(f"\n[FAIL] Connection error: {e}")
        return False


def test_post_permission(page_id: str, access_token: str) -> bool:
    """Test if the token has posting permission (without actually posting)."""
    try:
        url = f"https://graph.facebook.com/v21.0/{page_id}/feed"
        params = {"access_token": access_token}
        # Use GET to check if we can access the feed endpoint
        response = requests.get(url, params=params, timeout=10)
        result = response.json()

        if 'data' in result or response.status_code == 200:
            print("[OK] Token has feed access permission")
            return True
        else:
            error = result.get('error', {})
            print(f"[WARNING] Feed access check: {error.get('message', result)}")
            return False
    except Exception as e:
        print(f"[WARNING] Could not verify post permission: {e}")
        return False


def main():
    print("=" * 70)
    print("  FACEBOOK GRAPH API SETUP")
    print("  For Personal AI Employee System")
    print("=" * 70)
    print()

    # Check existing config
    config = load_config()
    if config.get('page_id') and config.get('access_token'):
        print(f"Existing config found: Page ID = {config['page_id']}")
        if test_token(config['page_id'], config['access_token']):
            print("\nYour existing configuration is working!")
            choice = input("\nDo you want to reconfigure? (y/N): ").strip().lower()
            if choice != 'y':
                print("Keeping existing config. Done!")
                return
        else:
            print("\nExisting token is invalid. Let's set up a new one.")
    print()

    # Step 1: Facebook Page
    print("-" * 70)
    print("STEP 1: Facebook Page")
    print("-" * 70)
    print()
    print("The Graph API posts to Facebook PAGES (not personal profiles).")
    print("If you don't have a Page, create one now:")
    print("  -> Go to Facebook > Menu > Pages > Create New Page")
    print("  -> Name it anything (e.g., 'My AI Posts')")
    print()

    open_pages = input("Open Facebook Pages in browser? (Y/n): ").strip().lower()
    if open_pages != 'n':
        webbrowser.open("https://www.facebook.com/pages/create/")
        print("Browser opened. Create your Page, then come back here.")
        input("\nPress Enter when your Page is ready...")

    print()

    # Step 2: Facebook App
    print("-" * 70)
    print("STEP 2: Create a Facebook App")
    print("-" * 70)
    print()
    print("You need a Facebook App to get an API access token.")
    print()
    print("Steps:")
    print("  1. Go to developers.facebook.com")
    print("  2. Click 'My Apps' (top right)")
    print("  3. Click 'Create App'")
    print("  4. Select 'Other' as use case")
    print("  5. Select 'Business' as app type")
    print("  6. Name it anything (e.g., 'AI Employee')")
    print("  7. Once created, note the App ID")
    print()

    open_dev = input("Open Facebook Developers in browser? (Y/n): ").strip().lower()
    if open_dev != 'n':
        webbrowser.open("https://developers.facebook.com/apps/")
        print("Browser opened.")
        input("\nPress Enter when your App is created...")

    print()

    # Step 3: Get Page Access Token
    print("-" * 70)
    print("STEP 3: Get Page Access Token")
    print("-" * 70)
    print()
    print("Use the Graph API Explorer to generate a token:")
    print()
    print("  1. Go to: developers.facebook.com/tools/explorer/")
    print("  2. Select your App from the dropdown (top right)")
    print("  3. Click 'Generate Access Token'")
    print("  4. Select permissions:")
    print("     - pages_manage_posts")
    print("     - pages_read_engagement")
    print("     - pages_show_list")
    print("  5. Click 'Generate Access Token' and authorize")
    print("  6. IMPORTANT: After generating, click the info icon (i)")
    print("     next to the token, then click 'Open in Access Token Tool'")
    print("     to see if it's a Page token or User token.")
    print()
    print("  To get a PAGE token specifically:")
    print("  7. In the Explorer, change the dropdown from 'User Token'")
    print("     to your Page name - this gives you a Page Access Token")
    print()

    open_explorer = input("Open Graph API Explorer in browser? (Y/n): ").strip().lower()
    if open_explorer != 'n':
        webbrowser.open("https://developers.facebook.com/tools/explorer/")
        print("Browser opened.")

    print()
    print("Now enter your credentials:")
    print()

    page_id = input("  Page ID (numeric, from your Page's About section): ").strip()
    if not page_id:
        print("Page ID is required. Aborting.")
        sys.exit(1)

    print()
    access_token = input("  Page Access Token (long string from Explorer): ").strip()
    if not access_token:
        print("Access token is required. Aborting.")
        sys.exit(1)

    print()
    print("-" * 70)
    print("STEP 4: Testing Connection")
    print("-" * 70)
    print()

    if test_token(page_id, access_token):
        test_post_permission(page_id, access_token)

        # Save config
        config = {
            "page_id": page_id,
            "access_token": access_token,
            "setup_date": __import__('datetime').datetime.now().isoformat(),
        }
        save_config(config)

        print()
        print("=" * 70)
        print("  SETUP COMPLETE!")
        print("=" * 70)
        print()
        print("Your Facebook Graph API is configured and ready.")
        print("The orchestrator will now automatically post approved files")
        print("from /Facebook/Approved/ to your Facebook Page.")
        print()
        print("NOTE: The default token expires in ~1 hour.")
        print("For a long-lived token (60 days), run:")
        print(f"  python {Path(__file__).name} --extend-token")
        print()
    else:
        print("\nSetup failed. Please check your Page ID and Access Token.")
        print("Make sure you selected the correct Page in Graph API Explorer.")
        sys.exit(1)


def extend_token():
    """Exchange a short-lived token for a long-lived one (60 days)."""
    print("=" * 70)
    print("  EXTEND TOKEN LIFETIME")
    print("=" * 70)
    print()

    config = load_config()
    if not config.get('access_token'):
        print("No existing token found. Run setup first: python facebook_setup.py")
        sys.exit(1)

    print("To extend your token, you need your App ID and App Secret.")
    print("Find these at: developers.facebook.com > Your App > Settings > Basic")
    print()

    app_id = input("  App ID: ").strip()
    app_secret = input("  App Secret: ").strip()

    if not app_id or not app_secret:
        print("Both App ID and App Secret are required.")
        sys.exit(1)

    try:
        url = "https://graph.facebook.com/v21.0/oauth/access_token"
        params = {
            "grant_type": "fb_exchange_token",
            "client_id": app_id,
            "client_secret": app_secret,
            "fb_exchange_token": config['access_token'],
        }
        response = requests.get(url, params=params, timeout=15)
        result = response.json()

        if 'access_token' in result:
            config['access_token'] = result['access_token']
            config['token_type'] = 'long_lived'
            config['extended_date'] = __import__('datetime').datetime.now().isoformat()
            save_config(config)

            print()
            print("[OK] Token extended successfully!")
            print("New token is valid for ~60 days.")
            print()

            # Verify the new token
            test_token(config['page_id'], config['access_token'])
        else:
            error = result.get('error', {})
            print(f"\n[FAIL] Could not extend token: {error.get('message', result)}")

    except Exception as e:
        print(f"\n[FAIL] Error: {e}")


if __name__ == "__main__":
    if "--extend-token" in sys.argv:
        extend_token()
    else:
        main()

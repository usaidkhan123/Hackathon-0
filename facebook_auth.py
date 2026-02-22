"""
facebook_auth.py - Simple Facebook Authentication
Sole purpose: Log in to Facebook and save the session persistently
"""

import asyncio
import sys
import os
from pathlib import Path
from playwright.async_api import async_playwright

# Fix Windows Unicode encoding
sys.stdout.reconfigure(encoding='utf-8', errors='replace')
os.environ['PYTHONIOENCODING'] = 'utf-8'

FB_BROWSER_DIR = Path.home() / ".facebook-mcp" / "browser-data"

async def facebook_auth():
    """Open Facebook, wait for manual login, and save the session."""
    print("=" * 80)
    print("FACEBOOK AUTHENTICATION")
    print("=" * 80)
    print()

    # Create browser profile directory
    FB_BROWSER_DIR.mkdir(parents=True, exist_ok=True)
    print(f"[OK] Browser profile directory: {FB_BROWSER_DIR}")
    print()

    # Launch Playwright with async with for proper lifecycle
    async with async_playwright() as p:
        print("Starting browser...")
        browser = await p.chromium.launch_persistent_context(
            user_data_dir=str(FB_BROWSER_DIR),
            headless=False,
            args=[
                '--disable-blink-features=AutomationControlled',
                '--disable-dev-shm-usage',
                '--no-first-run',
                '--no-default-browser-check',
            ],
            ignore_https_errors=True,
        )

        page = browser.pages[0] if browser.pages else await browser.new_page()

        # Inject anti-detection JavaScript
        await page.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', { get: () => false });
        """)

        print("[OK] Browser launched")
        print()

        # Navigate to Facebook
        print("Opening Facebook...")
        try:
            await page.goto("https://www.facebook.com/", wait_until="commit", timeout=30000)
        except Exception as e:
            print(f"Navigation note: {e}")

        await page.wait_for_timeout(5000)
        current_url = page.url.lower()
        print(f"Current URL: {current_url}")
        print()

        # Check if login form is visible (URL may NOT contain "login")
        login_form_visible = False
        try:
            password_field = page.locator('input[name="pass"], input[type="password"]').first
            login_form_visible = await password_field.count() > 0
            if login_form_visible:
                print("[!] Login form detected on page (even though URL looks logged in)")
        except Exception:
            pass

        # Check if already logged in
        if not login_form_visible and "login" not in current_url and "checkpoint" not in current_url:
            print("[OK] ALREADY LOGGED IN TO FACEBOOK!")
            print()
            print("Session is saved at:", FB_BROWSER_DIR)
            await browser.close()
            return True

        # Not logged in - wait for user to log in
        print("=" * 80)
        print("NOT LOGGED IN - PLEASE LOG IN MANUALLY")
        print("=" * 80)
        print()
        print("A browser window should be open with Facebook login page.")
        print()
        print("STEPS:")
        print("  1. Enter your email or phone number")
        print("  2. Enter your password")
        print("  3. Complete 2FA if prompted (wait for code)")
        print("  4. Enter the code")
        print("  5. Wait for home page to fully load")
        print()
        print("WARNING: DO NOT use 'Login with Google' - it causes OAuth errors!")
        print()
        print("YOU HAVE UNLIMITED TIME - take as long as needed!")
        print()
        print("=" * 80)
        print()

        # Wait for login - check every 3 seconds
        print("Checking for login every 3 seconds...")
        check_count = 0
        authenticated = False

        while not authenticated:
            try:
                await page.wait_for_timeout(3000)
                check_count += 1

                # Check if login form has disappeared (user logged in)
                try:
                    pw_field = page.locator('input[name="pass"], input[type="password"]').first
                    still_login = await pw_field.count() > 0
                except Exception:
                    still_login = False

                if not still_login:
                    print()
                    print("=" * 80)
                    print("[OK] LOGIN DETECTED! (login form is gone)")
                    print("=" * 80)
                    current_url = page.url.lower()
                    print(f"Current URL: {current_url}")
                    print()
                    print("Waiting for page to fully load...")
                    await page.wait_for_timeout(5000)
                    print("[OK] Page loaded")
                    authenticated = True
                    break

                # Show progress every 20 checks (60 seconds)
                if check_count % 20 == 0:
                    elapsed = check_count * 3
                    print(f"Still waiting... ({elapsed}s elapsed)")

            except Exception as e:
                print(f"Error during wait: {e}")
                await page.wait_for_timeout(3000)
                continue

        # Keep browser open for 10 more seconds to ensure cookies are saved
        print()
        print("Keeping browser open for 10 seconds to save session...")
        for i in range(10, 0, -1):
            print(f"  {i}...")
            await page.wait_for_timeout(1000)

        await browser.close()
        print()
        print("=" * 80)
        print("[OK] AUTHENTICATION COMPLETE!")
        print("=" * 80)
        print()
        print(f"Session saved to: {FB_BROWSER_DIR}")
        print()
        print("You can now use the orchestrator to post to Facebook!")
        print()
        return True


if __name__ == "__main__":
    try:
        result = asyncio.run(facebook_auth())
        if result:
            print("SUCCESS - Authentication complete. Ready to post!")
            exit(0)
        else:
            print("FAILED - Authentication incomplete")
            exit(1)
    except Exception as e:
        print(f"ERROR: {e}")
        exit(1)

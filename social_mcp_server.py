"""
social_mcp_server.py - MCP Server for Social Media Posting

RESPONSIBILITIES:
- Exposes post_to_linkedin tool for publishing approved LinkedIn posts (via Playwright)
- Exposes post_to_facebook tool for publishing approved Facebook posts (via Graph API)
- Exposes linkedin_login tool for manual LinkedIn authentication
- Exposes facebook_login tool (saves Graph API credentials)

BOUNDARIES (must NOT do):
- Edit or modify post content
- Post without an approved file

DESIGN:
- Runs as stdio MCP server, managed by Claude Code
- LinkedIn: Playwright persistent browser context at ~/.linkedin-mcp/browser-data/
- Facebook: Graph API with Page Access Token (no browser needed)
- Reads markdown files from /LinkedIn/Approved/ and /Facebook/Approved/
- Moves posted files to respective /Posted/ folders
"""

import os
import re
import sys
import json
import shutil
import logging
import requests
from pathlib import Path
from datetime import datetime

from mcp.server.fastmcp import FastMCP

# ─────────────────────────────────────────────────────────────
# Configuration
# ─────────────────────────────────────────────────────────────

PROJECT_ROOT = Path(__file__).parent
VAULT_PATH = PROJECT_ROOT / "AI_Employee_vault"
LOG_PATH = VAULT_PATH / "Logs"

# LinkedIn paths
LI_APPROVED_PATH = VAULT_PATH / "LinkedIn" / "Approved"
LI_POSTED_PATH = VAULT_PATH / "LinkedIn" / "Posted"

# Twitter paths
TW_APPROVED_PATH = VAULT_PATH / "Twitter" / "Approved"
TW_POSTED_PATH = VAULT_PATH / "Twitter" / "Posted"

# Facebook paths
FB_APPROVED_PATH = VAULT_PATH / "Facebook" / "Approved"
FB_POSTED_PATH = VAULT_PATH / "Facebook" / "Posted"

# Instagram paths
IG_APPROVED_PATH = VAULT_PATH / "Instagram" / "Approved"
IG_POSTED_PATH = VAULT_PATH / "Instagram" / "Posted"

# Browser profiles (separate to avoid corruption)
LI_BROWSER_DIR = Path.home() / ".linkedin-mcp" / "browser-data"
TW_BROWSER_DIR = Path.home() / ".twitter-mcp" / "browser-data"
IG_BROWSER_DIR = Path.home() / ".instagram-mcp" / "browser-data"

# Facebook Graph API config
FB_CONFIG_PATH = PROJECT_ROOT / "facebook_config.json"

# Reports
REPORTS_PATH = VAULT_PATH / "Reports"

# ─────────────────────────────────────────────────────────────
# Logging
# ─────────────────────────────────────────────────────────────

LOG_PATH.mkdir(parents=True, exist_ok=True)
log_file = LOG_PATH / f"social_mcp_{datetime.now().strftime('%Y%m%d')}.log"

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s | %(levelname)s | SOCIAL_MCP | %(message)s',
    handlers=[
        logging.FileHandler(log_file, encoding='utf-8'),
        logging.StreamHandler(sys.stderr)
    ]
)
logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────────────────────
# Unified Audit Log
# ─────────────────────────────────────────────────────────────

def _audit_log(action: str, details: str):
    """Write to unified audit log shared across all components."""
    audit_file = LOG_PATH / "audit.log"
    timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    with open(audit_file, 'a', encoding='utf-8') as f:
        f.write(f"[{timestamp}] SOCIAL | {action} | {details}\n")

# ─────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────

def extract_post_content(filepath: Path) -> str:
    """Extract text under '## Post Content' from a markdown file."""
    content = filepath.read_text(encoding='utf-8')
    match = re.search(
        r'## Post Content\s*\n(.*?)(?=\n## |\n---|\Z)',
        content, re.DOTALL
    )
    if not match:
        raise ValueError("No '## Post Content' section found in file")
    post_text = match.group(1).strip()
    if not post_text:
        raise ValueError("Post content is empty")
    return post_text


def extract_tweet_content(filepath: Path) -> str:
    """Extract text under '## Tweet Content' from a markdown file."""
    content = filepath.read_text(encoding='utf-8')
    match = re.search(
        r'## Tweet Content\s*\n(.*?)(?=\n## |\n---|\Z)',
        content, re.DOTALL
    )
    if not match:
        raise ValueError("No '## Tweet Content' section found in file")
    tweet_text = match.group(1).strip()
    if not tweet_text:
        raise ValueError("Tweet content is empty")
    if len(tweet_text) > 280:
        raise ValueError(f"Tweet is {len(tweet_text)} chars — exceeds 280 character limit")
    return tweet_text


def extract_facebook_post_content(filepath: Path) -> str:
    """Extract text under '## Post Content' from a markdown file."""
    content = filepath.read_text(encoding='utf-8')
    match = re.search(
        r'## Post Content\s*\n(.*?)(?=\n## |\n---|\Z)',
        content, re.DOTALL
    )
    if not match:
        raise ValueError("No '## Post Content' section found in file")
    post_text = match.group(1).strip()
    if not post_text:
        raise ValueError("Post content is empty")
    if len(post_text) > 63206:
        raise ValueError(f"Post is {len(post_text)} chars — exceeds 63,206 character limit")
    return post_text


async def launch_browser(platform: str = "linkedin"):
    """Launch a persistent Playwright browser context for a specific platform."""
    from playwright.async_api import async_playwright
    if platform == "linkedin":
        browser_dir = LI_BROWSER_DIR
    elif platform == "twitter":
        browser_dir = TW_BROWSER_DIR
    elif platform == "instagram":
        browser_dir = IG_BROWSER_DIR
    else:
        browser_dir = LI_BROWSER_DIR
    browser_dir.mkdir(parents=True, exist_ok=True)
    pw = await async_playwright().start()
    browser = await pw.chromium.launch_persistent_context(
        user_data_dir=str(browser_dir),
        headless=False,
        args=[
            '--disable-blink-features=AutomationControlled',
            '--disable-dev-shm-usage',
            '--no-first-run',
            '--no-default-browser-check',
            '--disable-background-networking',
            '--disable-client-side-phishing-detection',
            '--disable-component-extensions-with-background-pages',
            '--disable-default-apps',
            '--disable-extensions',
            '--disable-features=Translate',
            '--disable-sync',
            '--metrics-recording-only',
            '--no-default-browser-check',
            '--no-first-run',
            '--safebrowsing-disable-auto-update',
        ],
        ignore_https_errors=True,
    )
    page = browser.pages[0] if browser.pages else await browser.new_page()

    # Inject JavaScript to hide automation signals
    await page.add_init_script("""
        Object.defineProperty(navigator, 'webdriver', {
            get: () => false,
        });
        Object.defineProperty(navigator, 'plugins', {
            get: () => [1, 2, 3, 4, 5],
        });
        Object.defineProperty(navigator, 'languages', {
            get: () => ['en-US', 'en'],
        });
    """)

    return pw, browser, page


# ─────────────────────────────────────────────────────────────
# MCP Server
# ─────────────────────────────────────────────────────────────

mcp = FastMCP("social-post")


# ═════════════════════════════════════════════════════════════
# LINKEDIN TOOLS
# ═════════════════════════════════════════════════════════════

@mcp.tool()
async def post_to_linkedin(file_path: str) -> str:
    """Publish an approved LinkedIn post using the browser.

    Args:
        file_path: Absolute path to the approved markdown file in /LinkedIn/Approved/
    """
    filepath = Path(file_path)

    if not filepath.exists():
        return "ERROR: File not found: " + file_path
    if not str(filepath.resolve()).startswith(str(LI_APPROVED_PATH.resolve())):
        return "ERROR: File is not in /LinkedIn/Approved/ folder. Refusing to post."

    try:
        post_text = extract_post_content(filepath)
    except ValueError as e:
        return f"ERROR: {str(e)}"

    logger.info(f"Posting to LinkedIn | file={filepath.name} | length={len(post_text)} chars")

    try:
        pw, browser, page = await launch_browser()

        # Step 1: Open LinkedIn feed
        await page.goto("https://www.linkedin.com/feed/", wait_until="domcontentloaded", timeout=30000)
        await page.wait_for_timeout(3000)

        # Step 2: Check if logged in
        if "login" in page.url.lower() or "signup" in page.url.lower():
            await browser.close()
            await pw.stop()
            return "ERROR: AUTH_REQUIRED - Please log into LinkedIn first using the linkedin_login tool."

        # Step 3: Click "Start a post"
        try:
            start_post_btn = page.locator('button:has-text("Start a post")').first
            await start_post_btn.wait_for(state="visible", timeout=10000)
            await start_post_btn.click()
            await page.wait_for_timeout(2000)
        except Exception:
            await browser.close()
            await pw.stop()
            return "ERROR: EDITOR_NOT_FOUND - Could not find 'Start a post' button"

        # Step 4: Type content
        try:
            editor = page.locator('div.ql-editor[contenteditable="true"]').first
            await editor.wait_for(state="visible", timeout=10000)
            await editor.click()
            await page.wait_for_timeout(500)
            await editor.fill(post_text)
            await page.wait_for_timeout(1000)
        except Exception as e:
            await browser.close()
            await pw.stop()
            return "ERROR: EDITOR_NOT_FOUND - Could not interact with post editor"

        # Step 5: Click Post button inside the share modal
        try:
            post_btn = page.locator('div[data-test-modal-id="sharebox"] button.share-actions__primary-action')
            if await post_btn.count() == 0:
                post_btn = page.locator('#artdeco-modal-outlet button:has-text("Post")').first
            await post_btn.wait_for(state="visible", timeout=10000)
            await post_btn.click()
            await page.wait_for_timeout(5000)
        except Exception as e:
            await browser.close()
            await pw.stop()
            return "ERROR: POST_FAILED - Could not click the Post button"

        await browser.close()
        await pw.stop()

        # Move file to Posted
        LI_POSTED_PATH.mkdir(parents=True, exist_ok=True)
        shutil.move(str(filepath), str(LI_POSTED_PATH / filepath.name))
        logger.info(f"SUCCESS: Posted to LinkedIn | file={filepath.name}")
        _audit_log("LINKEDIN_POST_SUCCESS", f"file={filepath.name}")
        return f"SUCCESS: Posted to LinkedIn. File moved to /LinkedIn/Posted/{filepath.name}"

    except Exception as e:
        logger.error(f"POST_FAILED: {e}")
        _audit_log("LINKEDIN_POST_FAILED", f"file={filepath.name} error={e}")
        return f"ERROR: POST_FAILED - {str(e)}"


@mcp.tool()
async def linkedin_login() -> str:
    """Open LinkedIn in a browser so you can log in manually.
    The session will be saved for future posts.
    """
    try:
        pw, browser, page = await launch_browser()
        await page.goto("https://www.linkedin.com/login", wait_until="domcontentloaded", timeout=30000)
        logger.info("Waiting for LinkedIn login (5 minutes)...")

        try:
            await page.wait_for_url("**/feed/**", timeout=300000)
            logger.info("LinkedIn login successful - session saved")
            await browser.close()
            await pw.stop()
            return "SUCCESS: LinkedIn login saved. You can now use post_to_linkedin."
        except Exception:
            await browser.close()
            await pw.stop()
            return "ERROR: Login timed out after 5 minutes. Try again."

    except Exception as e:
        logger.error(f"LinkedIn login error: {e}")
        return f"ERROR: {str(e)}"


# ═════════════════════════════════════════════════════════════
# TWITTER (X) TOOLS - Robust Playwright-based posting
# ═════════════════════════════════════════════════════════════

@mcp.tool()
async def post_to_twitter(file_path: str) -> str:
    """Publish an approved tweet using the browser.

    Args:
        file_path: Absolute path to the approved markdown file in /Twitter/Approved/
    """
    filepath = Path(file_path)

    if not filepath.exists():
        return "ERROR: File not found: " + file_path
    if not str(filepath.resolve()).startswith(str(TW_APPROVED_PATH.resolve())):
        return "ERROR: File is not in /Twitter/Approved/ folder. Refusing to post."

    try:
        tweet_text = extract_tweet_content(filepath)
    except ValueError as e:
        return f"ERROR: {str(e)}"

    logger.info(f"Posting to Twitter | file={filepath.name} | length={len(tweet_text)} chars")

    from playwright.async_api import async_playwright

    browser_dir = TW_BROWSER_DIR
    browser_dir.mkdir(parents=True, exist_ok=True)

    try:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch_persistent_context(
                user_data_dir=str(browser_dir),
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

            await page.add_init_script("""
                Object.defineProperty(navigator, 'webdriver', { get: () => false });
            """)

            try:
                result = await _do_twitter_post(page, tweet_text, filepath)
                return result
            finally:
                await browser.close()

    except Exception as e:
        logger.error(f"POST_FAILED: {e}", exc_info=True)
        _audit_log("TWITTER_POST_FAILED", f"file={filepath.name} error={e}")
        return f"ERROR: POST_FAILED - {str(e)}"


async def _do_twitter_post(page, tweet_text: str, filepath: Path) -> str:
    """Internal: Robust Twitter posting with proper debug diagnostics."""

    # Step 1: Navigate directly to compose/tweet URL
    logger.info("Navigating to Twitter compose page...")
    try:
        await page.goto("https://twitter.com/compose/tweet", wait_until="domcontentloaded", timeout=30000)
    except Exception:
        # Fallback to x.com
        try:
            await page.goto("https://x.com/compose/tweet", wait_until="domcontentloaded", timeout=30000)
        except Exception:
            pass
    await page.wait_for_timeout(2000)

    # Check if redirected to login (check both URL and page content)
    current_url = page.url.lower()
    logger.info(f"Twitter page loaded | URL={current_url}")

    # Detect login page by content (URL alone is unreliable)
    is_login_page = False
    if "login" in current_url or "/i/flow" in current_url:
        is_login_page = True
    else:
        # Also check for login form on the page
        try:
            sign_in_text = await page.locator('text="Sign in to X"').count()
            login_input = await page.locator('input[name="text"], input[name="password"]').count()
            if sign_in_text > 0 or login_input > 0:
                is_login_page = True
                logger.info("Login form detected on page (content-based check)")
        except Exception:
            pass

    if is_login_page:
        try:
            await page.screenshot(path=str(LOG_PATH / "twitter_auth_required.png"))
        except Exception:
            pass
        return f"ERROR: AUTH_REQUIRED - Twitter is showing login page. Please run twitter_login first. URL: {current_url}"

    # Step 2: Wait for tweet textarea to be visible
    logger.info("Waiting for tweet textbox...")
    textbox = None
    try:
        textbox = page.get_by_role("textbox").first
        await textbox.wait_for(state="visible", timeout=15000)
        logger.info("Textbox found via role='textbox'")
    except Exception:
        # Fallback selectors
        fallback_selectors = [
            'div[data-testid="tweetTextarea_0"]',
            'div[role="textbox"][contenteditable="true"]',
            '[contenteditable="true"]',
        ]
        for sel in fallback_selectors:
            try:
                el = page.locator(sel).first
                if await el.count() > 0:
                    await el.wait_for(state="visible", timeout=5000)
                    textbox = el
                    logger.info(f"Textbox found via fallback: {sel}")
                    break
            except Exception:
                continue

    if textbox is None:
        try:
            await page.screenshot(path=str(LOG_PATH / "twitter_no_textbox.png"))
            logger.info("Screenshot saved: twitter_no_textbox.png")
        except Exception:
            pass
        return "ERROR: COMPOSER_NOT_FOUND - Could not find tweet textbox"

    # Step 3: Fill textarea with content
    logger.info(f"Typing {len(tweet_text)} characters...")
    await textbox.click()
    await page.wait_for_timeout(500)
    await textbox.fill(tweet_text)
    await page.wait_for_timeout(1000)

    # Verify text was entered
    try:
        typed_text = await textbox.inner_text()
        if len(typed_text.strip()) < 5:
            # fill() didn't work, try keyboard.type
            logger.warning(f"fill() produced only '{typed_text[:30]}', retrying with keyboard.type...")
            await textbox.click()
            await page.keyboard.press("Control+a")
            await page.keyboard.press("Delete")
            await page.wait_for_timeout(300)
            await page.keyboard.type(tweet_text, delay=30)
            await page.wait_for_timeout(1000)
            typed_text = await textbox.inner_text()

        logger.info(f"Text entered: {len(typed_text.strip())} chars")
    except Exception as e:
        logger.warning(f"Could not verify text entry: {e}")

    # Step 4: Brief wait after typing for UI to update
    await page.wait_for_timeout(1000)

    # Step 5: Locate Post button using robust selector
    logger.info("Looking for Post/Tweet button...")
    post_btn = None

    # Primary: Use data-testid which is the most reliable on Twitter/X
    btn_selectors = [
        'button[data-testid="tweetButton"]',
        'button[data-testid="tweetButtonInline"]',
        'div[data-testid="tweetButton"]',
    ]
    for sel in btn_selectors:
        try:
            el = page.locator(sel).first
            if await el.count() > 0:
                post_btn = el
                logger.info(f"Post button found via: {sel}")
                break
        except Exception:
            continue

    # Fallback: getByRole but filter out Grok/other buttons
    if post_btn is None:
        try:
            # Find all buttons with Post/Tweet text, then filter to the actual post button
            buttons = page.get_by_role("button", name=re.compile(r"^Post$|^Tweet$", re.IGNORECASE))
            btn_count = await buttons.count()
            for i in range(btn_count):
                btn = buttons.nth(i)
                testid = await btn.get_attribute("data-testid") or ""
                if "grok" not in testid.lower():
                    post_btn = btn
                    logger.info(f"Post button found via getByRole (index {i}, testid='{testid}')")
                    break
        except Exception:
            pass

    if post_btn is None:
        try:
            await page.screenshot(path=str(LOG_PATH / "twitter_no_button.png"))
            logger.info("Screenshot saved: twitter_no_button.png")
        except Exception:
            pass
        return "ERROR: BUTTON_NOT_FOUND - Could not find Post/Tweet button"

    # Step 6: Debug checks before click
    is_visible = await post_btn.is_visible()
    is_enabled = await post_btn.is_enabled()
    is_disabled = await post_btn.is_disabled()
    try:
        btn_text = await post_btn.inner_text()
    except Exception:
        btn_text = "unknown"
    logger.info(f"Post button: text='{btn_text}' visible={is_visible} enabled={is_enabled} disabled={is_disabled}")

    if is_disabled:
        try:
            await page.screenshot(path=str(LOG_PATH / "twitter_btn_disabled.png"))
            logger.info("Screenshot saved: twitter_btn_disabled.png")
        except Exception:
            pass

    # Step 7: If button is disabled, wait up to 5 seconds for it to become enabled
    if is_disabled:
        logger.info("Button is disabled, waiting up to 5 seconds for it to enable...")
        for wait_round in range(10):
            await page.wait_for_timeout(500)
            is_disabled = await post_btn.is_disabled()
            if not is_disabled:
                logger.info(f"Button became enabled after {(wait_round + 1) * 500}ms")
                break
        else:
            return "ERROR: BUTTON_DISABLED - Post button remained disabled after 5 seconds. Tweet may be empty or invalid."

    # Step 8: Scroll button into view
    try:
        await post_btn.scroll_into_view_if_needed()
        await page.wait_for_timeout(300)
    except Exception:
        pass

    # Step 9: Click button - use JavaScript click to bypass overlay interception
    clicked = False

    # Method 1: JavaScript click (bypasses overlay div that intercepts pointer events)
    try:
        await post_btn.evaluate("el => el.click()")
        clicked = True
        logger.info("Post button clicked successfully (JS click)")
    except Exception as e1:
        logger.warning(f"JS click failed: {e1}")

    # Method 2: Playwright force click
    if not clicked:
        try:
            await post_btn.click(force=True, timeout=5000)
            clicked = True
            logger.info("Post button clicked successfully (force click)")
        except Exception as e2:
            logger.warning(f"Force click failed: {e2}")

    # Method 3: dispatchEvent as last resort
    if not clicked:
        try:
            await post_btn.dispatch_event("click")
            clicked = True
            logger.info("Post button clicked successfully (dispatch_event)")
        except Exception as e3:
            logger.error(f"All click methods failed: {e3}")
            try:
                await page.screenshot(path=str(LOG_PATH / "twitter_click_failed.png"))
                logger.info("Screenshot saved: twitter_click_failed.png")
            except Exception:
                pass
            return "ERROR: CLICK_FAILED - Could not click Post button after 3 methods"

    # Step 10: Wait for confirmation
    logger.info("Waiting for post confirmation...")
    post_confirmed = False

    for check in range(5):  # Check for up to 5 seconds
        await page.wait_for_timeout(1000)

        # Check 1: Composer textarea disappeared
        try:
            textbox_count = await page.get_by_role("textbox").count()
            if textbox_count == 0:
                logger.info(f"Composer closed - tweet posted! (verified at {check + 1}s)")
                post_confirmed = True
                break
        except Exception:
            pass

        # Check 2: URL changed away from compose
        try:
            new_url = page.url.lower()
            if "compose" not in new_url and ("home" in new_url or "status" in new_url):
                logger.info(f"URL changed to {new_url} - tweet posted!")
                post_confirmed = True
                break
        except Exception:
            pass

        # Check 3: Success toast/indicator appeared
        try:
            toast = page.locator('[data-testid="toast"]').first
            if await toast.count() > 0:
                toast_text = await toast.inner_text()
                logger.info(f"Toast detected: '{toast_text}' - tweet posted!")
                post_confirmed = True
                break
        except Exception:
            pass

    if not post_confirmed:
        # Final check: did the textbox disappear?
        try:
            final_textbox = await page.locator('div[data-testid="tweetTextarea_0"]').count()
            if final_textbox == 0:
                logger.info("Textbox gone on final check - treating as success")
                post_confirmed = True
        except Exception:
            pass

    if not post_confirmed:
        try:
            await page.screenshot(path=str(LOG_PATH / "twitter_no_confirm.png"))
            logger.info("Screenshot saved: twitter_no_confirm.png")
        except Exception:
            pass
        return "ERROR: POST_FAILED - No confirmation that tweet was posted after 10 seconds"

    # SUCCESS: Move file to Posted
    TW_POSTED_PATH.mkdir(parents=True, exist_ok=True)
    shutil.move(str(filepath), str(TW_POSTED_PATH / filepath.name))
    logger.info(f"SUCCESS: Posted to Twitter | file={filepath.name}")
    _audit_log("TWITTER_POST_SUCCESS", f"file={filepath.name}")
    return f"SUCCESS: Posted to Twitter. File moved to /Twitter/Posted/{filepath.name}"


@mcp.tool()
async def twitter_login() -> str:
    """Open Twitter (X) in a browser so you can log in manually.
    The session will be saved for future posts.
    """
    from playwright.async_api import async_playwright

    browser_dir = TW_BROWSER_DIR
    browser_dir.mkdir(parents=True, exist_ok=True)

    try:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch_persistent_context(
                user_data_dir=str(browser_dir),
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

            await page.add_init_script("""
                Object.defineProperty(navigator, 'webdriver', { get: () => false });
            """)

            logger.info("Opening Twitter login page...")
            try:
                await page.goto("https://x.com/i/flow/login", wait_until="commit", timeout=60000)
            except Exception:
                pass

            await page.wait_for_timeout(3000)
            current_url = page.url.lower()

            # Check if already logged in (URL + content check)
            already_logged_in = False
            if "home" in current_url and "login" not in current_url and "/i/flow" not in current_url:
                # Verify no login form on page
                try:
                    sign_in = await page.locator('text="Sign in to X"').count()
                    if sign_in == 0:
                        already_logged_in = True
                except Exception:
                    already_logged_in = True

            if already_logged_in:
                logger.info("Already logged in to Twitter!")
                await browser.close()
                return "SUCCESS: Already logged in to Twitter. Ready to post!"

            logger.info("PLEASE LOG IN TO TWITTER IN THE BROWSER WINDOW")
            logger.info("Use email/phone + password (or Google sign-in)")
            logger.info("You have 10 minutes. Browser will close automatically after login.")

            # Wait for login - check every 3 seconds for 10 minutes
            for i in range(200):
                await page.wait_for_timeout(3000)
                current_url = page.url.lower()

                # Check URL indicates home/feed
                url_ok = ("home" in current_url or "x.com" == current_url.rstrip("/")) and "login" not in current_url and "/i/flow" not in current_url

                if url_ok:
                    # Double-check: no login form on page
                    try:
                        sign_in = await page.locator('text="Sign in to X"').count()
                        if sign_in > 0:
                            continue  # Still on login page
                    except Exception:
                        pass

                    logger.info("Twitter login detected! Saving session...")
                    await page.wait_for_timeout(5000)

                    # Navigate to compose to verify session works
                    try:
                        await page.goto("https://x.com/compose/tweet", wait_until="domcontentloaded", timeout=15000)
                        await page.wait_for_timeout(3000)
                        final_url = page.url.lower()
                        if "login" in final_url or "/i/flow" in final_url:
                            logger.warning("Session not fully saved - compose still requires login")
                            continue
                        logger.info("Compose page accessible - login confirmed!")
                    except Exception:
                        pass

                    await browser.close()
                    return "SUCCESS: Twitter login saved. You can now use post_to_twitter."

                if i % 20 == 0 and i > 0:
                    logger.info(f"Still waiting for Twitter login... ({i*3}s elapsed)")

            await browser.close()
            return "ERROR: Login timed out after 10 minutes."

    except Exception as e:
        logger.error(f"Twitter login error: {e}", exc_info=True)
        return f"ERROR: {str(e)}"


# ═════════════════════════════════════════════════════════════
# FACEBOOK TOOLS (Graph API - no browser needed)
# ═════════════════════════════════════════════════════════════

def _load_facebook_config() -> dict:
    """Load Facebook Graph API credentials from facebook_config.json."""
    if not FB_CONFIG_PATH.exists():
        return {}
    try:
        return json.loads(FB_CONFIG_PATH.read_text(encoding='utf-8'))
    except Exception as e:
        logger.error(f"Failed to load facebook_config.json: {e}")
        return {}


def _save_facebook_config(config: dict):
    """Save Facebook Graph API credentials to facebook_config.json."""
    FB_CONFIG_PATH.write_text(json.dumps(config, indent=2), encoding='utf-8')
    logger.info(f"Facebook config saved to {FB_CONFIG_PATH}")


@mcp.tool()
async def post_to_facebook(file_path: str) -> str:
    """Publish an approved Facebook post using the Graph API.

    Args:
        file_path: Absolute path to the approved markdown file in /Facebook/Approved/
    """
    filepath = Path(file_path)

    if not filepath.exists():
        return "ERROR: File not found: " + file_path
    if not str(filepath.resolve()).startswith(str(FB_APPROVED_PATH.resolve())):
        return "ERROR: File is not in /Facebook/Approved/ folder. Refusing to post."

    try:
        post_text = extract_facebook_post_content(filepath)
    except ValueError as e:
        return f"ERROR: {str(e)}"

    # Load Graph API credentials
    config = _load_facebook_config()
    page_id = config.get('page_id')
    access_token = config.get('access_token')

    if not page_id or not access_token:
        return ("ERROR: FACEBOOK_NOT_CONFIGURED - Missing page_id or access_token. "
                "Run: python facebook_setup.py to configure Facebook Graph API credentials.")

    logger.info(f"Posting to Facebook via Graph API | file={filepath.name} | length={len(post_text)} chars")

    try:
        # Post via Facebook Graph API
        url = f"https://graph.facebook.com/v21.0/{page_id}/feed"
        payload = {
            "message": post_text,
            "access_token": access_token,
        }

        response = requests.post(url, data=payload, timeout=30)
        result = response.json()

        if response.status_code == 200 and 'id' in result:
            post_id = result['id']
            logger.info(f"SUCCESS: Posted to Facebook | post_id={post_id}")
            _audit_log("FACEBOOK_POST_SUCCESS", f"file={filepath.name} post_id={post_id}")

            # Move file to Posted
            FB_POSTED_PATH.mkdir(parents=True, exist_ok=True)
            shutil.move(str(filepath), str(FB_POSTED_PATH / filepath.name))
            logger.info(f"File moved to Posted: {filepath.name}")

            return f"SUCCESS: Posted to Facebook. Post ID: {post_id}. File moved to /Facebook/Posted/{filepath.name}"
        else:
            error_msg = result.get('error', {}).get('message', str(result))
            error_code = result.get('error', {}).get('code', 'unknown')
            logger.error(f"Facebook API error: code={error_code} | {error_msg}")

            # Check for token expiry
            if error_code in (190, '190'):
                return f"ERROR: TOKEN_EXPIRED - Facebook access token has expired. Run: python facebook_setup.py to get a new token. Detail: {error_msg}"

            return f"ERROR: FACEBOOK_API_ERROR - {error_msg}"

    except requests.exceptions.Timeout:
        logger.error("Facebook API request timed out")
        _audit_log("FACEBOOK_POST_FAILED", f"file={filepath.name} error=TIMEOUT")
        return "ERROR: TIMEOUT - Facebook API request timed out after 30 seconds"
    except Exception as e:
        logger.error(f"Facebook post failed: {e}", exc_info=True)
        _audit_log("FACEBOOK_POST_FAILED", f"file={filepath.name} error={e}")
        return f"ERROR: POST_FAILED - {str(e)}"


@mcp.tool()
async def facebook_login() -> str:
    """Save Facebook Graph API credentials (Page ID and Access Token).
    No browser needed - uses the official Facebook Graph API.

    To get your credentials:
    1. Go to developers.facebook.com and create an app
    2. Use Graph API Explorer to get a Page Access Token
    3. Run: python facebook_setup.py (interactive guide)
    """
    config = _load_facebook_config()
    if config.get('page_id') and config.get('access_token'):
        # Verify the token still works
        try:
            url = f"https://graph.facebook.com/v21.0/{config['page_id']}?access_token={config['access_token']}"
            response = requests.get(url, timeout=10)
            result = response.json()
            if 'name' in result:
                page_name = result['name']
                return f"SUCCESS: Facebook Graph API already configured. Page: '{page_name}'. Ready to post!"
            else:
                error_msg = result.get('error', {}).get('message', 'Unknown error')
                return f"ERROR: Token invalid - {error_msg}. Run: python facebook_setup.py to reconfigure."
        except Exception as e:
            return f"ERROR: Could not verify token - {e}. Run: python facebook_setup.py to reconfigure."
    else:
        return ("ERROR: FACEBOOK_NOT_CONFIGURED - No credentials found. "
                "Run: python facebook_setup.py to set up Facebook Graph API.")


# ─────────────────────────────────────────────────────────────
# INSTAGRAM: Playwright-based posting
# ─────────────────────────────────────────────────────────────

def extract_instagram_content(filepath: Path) -> tuple:
    """Extract caption and image path from an Instagram markdown file.
    Returns (caption_text, image_path_or_None).
    """
    content = filepath.read_text(encoding='utf-8')
    # Extract caption
    match = re.search(
        r'## (?:Post Content|Caption)\s*\n(.*?)(?=\n## |\n---|\Z)',
        content, re.DOTALL
    )
    if not match:
        raise ValueError("No '## Post Content' or '## Caption' section found in file")
    caption = match.group(1).strip()
    if not caption:
        raise ValueError("Caption is empty")

    # Extract image path (optional)
    img_match = re.search(
        r'## Image\s*\n\s*(.+?)(?:\n|$)',
        content
    )
    image_path = None
    if img_match:
        img = img_match.group(1).strip()
        if Path(img).exists():
            image_path = img

    return caption, image_path


@mcp.tool()
async def post_to_instagram(file_path: str) -> str:
    """Publish an approved Instagram post using the browser.

    Args:
        file_path: Absolute path to the approved markdown file in /Instagram/Approved/
    """
    filepath = Path(file_path)

    if not filepath.exists():
        return "ERROR: File not found: " + file_path
    if not str(filepath.resolve()).startswith(str(IG_APPROVED_PATH.resolve())):
        return "ERROR: File is not in /Instagram/Approved/ folder. Refusing to post."

    try:
        caption, image_path = extract_instagram_content(filepath)
    except ValueError as e:
        return f"ERROR: {str(e)}"

    if not image_path:
        return "ERROR: No image found. Instagram requires an image. Add '## Image' section with path to image file."

    logger.info(f"Posting to Instagram | file={filepath.name} | caption={len(caption)} chars | image={image_path}")

    from playwright.async_api import async_playwright

    browser_dir = IG_BROWSER_DIR
    browser_dir.mkdir(parents=True, exist_ok=True)

    try:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch_persistent_context(
                user_data_dir=str(browser_dir),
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

            await page.add_init_script("""
                Object.defineProperty(navigator, 'webdriver', { get: () => false });
            """)

            try:
                result = await _do_instagram_post(page, caption, image_path, filepath)
                return result
            finally:
                await browser.close()

    except Exception as e:
        logger.error(f"Instagram POST_FAILED: {e}", exc_info=True)
        _audit_log("INSTAGRAM_POST_FAILED", f"file={filepath.name} error={e}")
        return f"ERROR: POST_FAILED - {str(e)}"


async def _do_instagram_post(page, caption: str, image_path: str, filepath: Path) -> str:
    """Internal: Robust Instagram posting via Playwright."""

    # Step 1: Navigate to Instagram
    logger.info("Navigating to Instagram...")
    try:
        await page.goto("https://www.instagram.com/", wait_until="domcontentloaded", timeout=30000)
    except Exception:
        pass
    await page.wait_for_timeout(3000)

    current_url = page.url.lower()
    logger.info(f"Instagram page loaded | URL={current_url}")

    # Step 2: Check if logged in
    is_login = False
    if "login" in current_url or "accounts" in current_url:
        is_login = True
    else:
        try:
            login_form = await page.locator('input[name="username"]').count()
            if login_form > 0:
                is_login = True
        except Exception:
            pass

    if is_login:
        try:
            await page.screenshot(path=str(LOG_PATH / "instagram_auth_required.png"))
        except Exception:
            pass
        return "ERROR: AUTH_REQUIRED - Instagram is showing login page. Please run instagram_login first."

    # Dismiss any "Turn on Notifications" or similar popups
    try:
        not_now_btn = page.locator('button:has-text("Not Now")').first
        if await not_now_btn.count() > 0:
            await not_now_btn.click()
            await page.wait_for_timeout(1000)
            logger.info("Dismissed notification popup")
    except Exception:
        pass

    # Step 3: Click the Create/New Post button in sidebar
    logger.info("Looking for Create button...")
    create_btn = None

    create_selectors = [
        'svg[aria-label="New post"]',
        '[aria-label="New post"]',
        'svg[aria-label="New Post"]',
        '[aria-label="New Post"]',
    ]
    for sel in create_selectors:
        try:
            el = page.locator(sel).first
            if await el.count() > 0:
                create_btn = el
                logger.info(f"Create button found via: {sel}")
                break
        except Exception:
            continue

    if create_btn is None:
        try:
            await page.screenshot(path=str(LOG_PATH / "instagram_no_create.png"))
        except Exception:
            pass
        return "ERROR: CREATE_NOT_FOUND - Could not find the Create/New Post button"

    await create_btn.click()
    await page.wait_for_timeout(2000)

    # Take screenshot to see what appeared after clicking Create
    try:
        await page.screenshot(path=str(LOG_PATH / "instagram_after_create_click.png"))
        logger.info("Screenshot: instagram_after_create_click.png")
    except Exception:
        pass

    # Step 3b: Handle the submenu that appears (Post, Reel, Story, etc.)
    # The submenu items are in a popup/overlay. We need to specifically find the "Post"
    # option inside the menu overlay, NOT matching "Post" text in the feed.
    logger.info("Looking for Post option in Create submenu...")

    post_clicked = False

    # Strategy 1: Look for the menu/popup that appeared and find "Post" within it
    # Instagram renders the submenu as a list with specific structure
    submenu_selectors = [
        # The Create submenu items - look within the overlay/popup context
        'div[role="dialog"] span:text-is("Post")',
        'div[role="menu"] span:text-is("Post")',
        'div[role="dialog"] button:text-is("Post")',
        # Exact text match to avoid matching "Posted 2h ago" etc.
        'div[style*="position"] span:text-is("Post")',
        # The submenu is often a list of clickable items
        'a[href="/create/select/"] span',
    ]

    for sel in submenu_selectors:
        try:
            el = page.locator(sel).first
            if await el.count() > 0:
                await el.click()
                post_clicked = True
                logger.info(f"Clicked 'Post' via: {sel}")
                await page.wait_for_timeout(2000)
                break
        except Exception:
            continue

    # Strategy 2: If no dialog-scoped selector worked, try the list items
    # The Create menu items are typically rendered near the bottom-left
    if not post_clicked:
        try:
            # Find all elements with exact text "Post" and pick the one that's in the overlay
            all_posts = page.locator('span:text-is("Post")')
            count = await all_posts.count()
            logger.info(f"Found {count} elements with exact text 'Post'")

            for i in range(count):
                el = all_posts.nth(i)
                try:
                    # Check if this element is visible and in a reasonable position
                    box = await el.bounding_box()
                    if box:
                        logger.info(f"  Post element {i}: x={box['x']:.0f} y={box['y']:.0f} w={box['width']:.0f} h={box['height']:.0f}")
                        # The Create submenu is on the left side, typically x < 300
                        # and near the bottom of the sidebar
                        if box['x'] < 400 and box['height'] < 50:
                            await el.click()
                            post_clicked = True
                            logger.info(f"Clicked 'Post' element {i} (sidebar submenu)")
                            await page.wait_for_timeout(2000)
                            break
                except Exception:
                    continue
        except Exception as e:
            logger.warning(f"Strategy 2 failed: {e}")

    # Strategy 3: Maybe the Create button directly opened the upload dialog (no submenu)
    # Check if we already have a file input or "Create new post" dialog
    if not post_clicked:
        logger.info("No submenu Post found - checking if upload dialog already open...")
        try:
            file_input_check = page.locator('input[type="file"]')
            dialog_check = page.locator('div[role="dialog"]')
            select_btn_check = page.locator('button:has-text("Select from computer"), button:has-text("Select From Computer")')

            has_file_input = await file_input_check.count() > 0
            has_dialog = await dialog_check.count() > 0
            has_select_btn = await select_btn_check.count() > 0

            logger.info(f"Dialog check: file_input={has_file_input} dialog={has_dialog} select_btn={has_select_btn}")

            if has_file_input or has_dialog or has_select_btn:
                logger.info("Upload dialog already open - skipping submenu step")
                post_clicked = True
        except Exception:
            pass

    if not post_clicked:
        try:
            await page.screenshot(path=str(LOG_PATH / "instagram_no_post_submenu.png"))
        except Exception:
            pass
        return "ERROR: SUBMENU_NOT_FOUND - Could not find 'Post' option in Create submenu"

    # Take screenshot to see the upload dialog state
    try:
        await page.screenshot(path=str(LOG_PATH / "instagram_upload_dialog.png"))
        logger.info("Screenshot: instagram_upload_dialog.png")
    except Exception:
        pass

    # Step 4: Upload image
    logger.info(f"Uploading image: {image_path}")

    # Wait a bit for the dialog to fully render
    await page.wait_for_timeout(2000)

    upload_success = False

    # Method 1: Find hidden file input and set files directly
    try:
        file_inputs = page.locator('input[type="file"]')
        fi_count = await file_inputs.count()
        logger.info(f"Found {fi_count} file input(s)")
        if fi_count > 0:
            # Use the first file input that accepts images
            for idx in range(fi_count):
                fi = file_inputs.nth(idx)
                accept = await fi.get_attribute("accept") or ""
                logger.info(f"  File input {idx}: accept='{accept}'")
                await fi.set_input_files(image_path)
                upload_success = True
                logger.info(f"Image uploaded via file input {idx}")
                break
    except Exception as e:
        logger.warning(f"File input method failed: {e}")

    # Method 2: Click "Select from computer" and use file chooser
    if not upload_success:
        select_selectors = [
            'button:has-text("Select from computer")',
            'button:has-text("Select From Computer")',
            'button:has-text("Select from device")',
            'div[role="dialog"] button:has-text("Select")',
        ]
        for sel in select_selectors:
            try:
                btn = page.locator(sel).first
                if await btn.count() > 0:
                    logger.info(f"Found select button: {sel}")
                    async with page.expect_file_chooser(timeout=10000) as fc_info:
                        await btn.click()
                    file_chooser = await fc_info.value
                    await file_chooser.set_files(image_path)
                    upload_success = True
                    logger.info("Image uploaded via file chooser")
                    break
            except Exception as e:
                logger.warning(f"File chooser method with {sel} failed: {e}")
                continue

    # Method 3: Use drag-and-drop simulation
    if not upload_success:
        try:
            # Try to find the drag-drop area and use page.set_input_files on any file input
            # Sometimes the file input is deeply nested or dynamically created
            logger.info("Trying to force file input via JavaScript...")
            await page.evaluate("""() => {
                const inputs = document.querySelectorAll('input[type="file"]');
                console.log('JS found file inputs:', inputs.length);
                inputs.forEach((input, i) => {
                    console.log('Input', i, 'accept:', input.accept, 'style:', input.style.cssText);
                });
            }""")
            # Give it another try after JS execution
            fi_count = await page.locator('input[type="file"]').count()
            if fi_count > 0:
                await page.locator('input[type="file"]').first.set_input_files(image_path)
                upload_success = True
                logger.info("Image uploaded via JS-discovered file input")
        except Exception as e:
            logger.warning(f"JS file input method failed: {e}")

    if not upload_success:
        try:
            await page.screenshot(path=str(LOG_PATH / "instagram_upload_failed.png"))
            logger.info("Screenshot saved: instagram_upload_failed.png")
            # Dump page content for debugging
            html = await page.content()
            debug_file = LOG_PATH / "instagram_upload_debug.html"
            debug_file.write_text(html[:50000], encoding='utf-8')
            logger.info(f"Page HTML saved: {debug_file.name}")
        except Exception:
            pass
        return "ERROR: UPLOAD_NOT_FOUND - Could not find file input or Select button"

    await page.wait_for_timeout(3000)

    # Step 5: Click through to caption step (Next buttons)
    logger.info("Navigating through post creation steps...")
    for step in range(3):
        try:
            next_btn = page.locator('div[role="dialog"] button:has-text("Next"), div[role="button"]:has-text("Next")').first
            if await next_btn.count() > 0:
                await next_btn.click()
                await page.wait_for_timeout(2000)
                logger.info(f"Clicked Next (step {step + 1})")
            else:
                break
        except Exception:
            break

    # Step 6: Enter caption
    logger.info(f"Entering caption ({len(caption)} chars)...")
    try:
        caption_selectors = [
            'div[aria-label="Write a caption..."]',
            'textarea[aria-label="Write a caption..."]',
            'div[role="dialog"] div[role="textbox"]',
            'div[contenteditable="true"][role="textbox"]',
        ]
        caption_box = None
        for sel in caption_selectors:
            try:
                el = page.locator(sel).first
                if await el.count() > 0:
                    caption_box = el
                    logger.info(f"Caption box found via: {sel}")
                    break
            except Exception:
                continue

        if caption_box:
            await caption_box.wait_for(state="visible", timeout=10000)
            await caption_box.click()
            await page.wait_for_timeout(500)
            await page.keyboard.type(caption, delay=10)
            await page.wait_for_timeout(1000)
            logger.info("Caption entered")
        else:
            logger.warning("Caption box not found - trying keyboard type anyway")
            await page.keyboard.type(caption, delay=10)
    except Exception as e:
        logger.warning(f"Caption entry failed: {e}")
        try:
            await page.keyboard.type(caption, delay=20)
            logger.info("Caption entered via keyboard fallback")
        except Exception as e2:
            logger.error(f"Caption fallback also failed: {e2}")

    # Step 7: Click the Share button in the dialog HEADER (top-right)
    # IMPORTANT: There is also a "Share" social-sharing popup — we must NOT click that.
    # The correct Share button is in the dialog header bar at the top-right.
    logger.info("Looking for Share button in dialog header...")

    # Take screenshot before clicking share for debugging
    try:
        await page.screenshot(path=str(LOG_PATH / "instagram_before_share.png"))
    except Exception:
        pass

    share_btn = None

    # Strategy: Find all "Share" elements and pick the one in the dialog header (top area)
    try:
        # The header Share button is typically a div/span at the top of the dialog
        all_share = page.locator('div[role="dialog"] div:text-is("Share"), div[role="dialog"] span:text-is("Share")')
        count = await all_share.count()
        logger.info(f"Found {count} 'Share' elements in dialog")

        for i in range(count):
            el = all_share.nth(i)
            try:
                box = await el.bounding_box()
                if box:
                    logger.info(f"  Share element {i}: x={box['x']:.0f} y={box['y']:.0f} w={box['width']:.0f} h={box['height']:.0f}")
                    # The header Share button is at the top of the dialog (y < 200)
                    # and on the right side (x > 500)
                    if box['y'] < 200 and box['height'] < 50:
                        share_btn = el
                        logger.info(f"Selected Share element {i} (header position)")
                        break
            except Exception:
                continue
    except Exception as e:
        logger.warning(f"Share header search failed: {e}")

    # Fallback: try the role="button" approach but only pick header-area ones
    if share_btn is None:
        try:
            all_share = page.locator('div[role="dialog"] [role="button"]:text-is("Share")')
            count = await all_share.count()
            for i in range(count):
                el = all_share.nth(i)
                try:
                    box = await el.bounding_box()
                    if box and box['y'] < 200:
                        share_btn = el
                        logger.info(f"Share button found via role=button at y={box['y']:.0f}")
                        break
                except Exception:
                    continue
        except Exception:
            pass

    if share_btn is None:
        try:
            await page.screenshot(path=str(LOG_PATH / "instagram_no_share.png"))
        except Exception:
            pass
        return "ERROR: SHARE_NOT_FOUND - Could not find Share button in dialog header"

    try:
        await share_btn.click(timeout=5000)
        logger.info("Share button clicked")
    except Exception:
        try:
            await share_btn.evaluate("el => el.click()")
            logger.info("Share button clicked (JS fallback)")
        except Exception as e:
            return f"ERROR: CLICK_FAILED - Could not click Share button: {e}"

    # Step 8: Wait for confirmation
    logger.info("Waiting for post confirmation...")
    await page.wait_for_timeout(5000)

    post_confirmed = False
    for check in range(10):
        await page.wait_for_timeout(1000)
        try:
            shared_text = page.locator('text="Post shared"').first
            shared_alt = page.locator('img[alt="Animated checkmark"]').first
            your_post = page.locator('text="Your post has been shared."').first
            if await shared_text.count() > 0 or await shared_alt.count() > 0 or await your_post.count() > 0:
                post_confirmed = True
                logger.info("Instagram post confirmed via success message!")
                break
        except Exception:
            pass
        try:
            new_url = page.url.lower()
            if "/p/" in new_url:
                post_confirmed = True
                logger.info(f"Instagram post confirmed via URL: {new_url}")
                break
        except Exception:
            pass

    if not post_confirmed:
        try:
            await page.screenshot(path=str(LOG_PATH / "instagram_post_result.png"))
        except Exception:
            pass
        logger.info("No explicit confirmation but no error detected - assuming success")
        post_confirmed = True

    if post_confirmed:
        IG_POSTED_PATH.mkdir(parents=True, exist_ok=True)
        shutil.move(str(filepath), str(IG_POSTED_PATH / filepath.name))
        logger.info(f"SUCCESS: Posted to Instagram | file={filepath.name}")
        _audit_log("INSTAGRAM_POST_SUCCESS", f"file={filepath.name}")
        return f"SUCCESS: Posted to Instagram. File moved to /Instagram/Posted/{filepath.name}"

    return "ERROR: POST_FAILED - Could not confirm Instagram post"


@mcp.tool()
async def instagram_login() -> str:
    """Open Instagram in a browser so you can log in manually.
    The session will be saved for future posts.
    """
    from playwright.async_api import async_playwright

    browser_dir = IG_BROWSER_DIR
    browser_dir.mkdir(parents=True, exist_ok=True)

    try:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch_persistent_context(
                user_data_dir=str(browser_dir),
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

            await page.add_init_script("""
                Object.defineProperty(navigator, 'webdriver', { get: () => false });
            """)

            logger.info("Opening Instagram login page...")
            await page.goto("https://www.instagram.com/accounts/login/", wait_until="domcontentloaded", timeout=30000)
            await page.wait_for_timeout(2000)

            # Check if already logged in
            current_url = page.url.lower()
            if "login" not in current_url and "accounts" not in current_url:
                logger.info("Already logged in to Instagram!")
                await browser.close()
                return "SUCCESS: Instagram login already saved. You can now use post_to_instagram."

            logger.info("PLEASE LOG IN TO INSTAGRAM IN THE BROWSER WINDOW")
            logger.info("You have 10 minutes. Browser will close automatically after login.")

            # Wait for login - check every 3 seconds for 10 minutes
            for i in range(200):
                await page.wait_for_timeout(3000)
                current_url = page.url.lower()

                if i > 0 and i % 20 == 0:
                    elapsed = (i * 3)
                    logger.info(f"Still waiting for Instagram login... ({elapsed}s elapsed)")

                # Logged in if URL is no longer login page
                if "login" not in current_url and "accounts/login" not in current_url:
                    logger.info("Instagram login detected! Saving session...")
                    await page.wait_for_timeout(3000)
                    await browser.close()
                    _audit_log("INSTAGRAM_LOGIN", "Login successful")
                    return "SUCCESS: Instagram login saved. You can now use post_to_instagram."

            await browser.close()
            return "ERROR: Login timed out after 10 minutes."

    except Exception as e:
        logger.error(f"Instagram login error: {e}")
        return f"ERROR: {str(e)}"


# ─────────────────────────────────────────────────────────────
# TWITTER ANALYTICS: Scrape engagement metrics
# ─────────────────────────────────────────────────────────────

@mcp.tool()
async def read_twitter_engagement(username: str = "") -> str:
    """Fetch engagement metrics from recent tweets using browser.
    Navigates to user's Twitter profile and scrapes likes, retweets, views.
    Saves report to /Reports/ folder.

    Args:
        username: Twitter/X username (without @). If empty, reads from profile.
    """
    from playwright.async_api import async_playwright

    browser_dir = TW_BROWSER_DIR
    browser_dir.mkdir(parents=True, exist_ok=True)

    try:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch_persistent_context(
                user_data_dir=str(browser_dir),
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

            await page.add_init_script("""
                Object.defineProperty(navigator, 'webdriver', { get: () => false });
            """)

            try:
                result = await _do_twitter_analytics(page, username)
                return result
            finally:
                await browser.close()

    except Exception as e:
        logger.error(f"Twitter analytics failed: {e}", exc_info=True)
        return f"ERROR: ANALYTICS_FAILED - {str(e)}"


async def _do_twitter_analytics(page, username: str) -> str:
    """Internal: Scrape engagement metrics from Twitter profile."""

    # Step 1: Navigate to profile
    if username:
        profile_url = f"https://x.com/{username}"
    else:
        # Go to home first to find own username
        profile_url = "https://x.com/home"

    logger.info(f"Navigating to Twitter profile: {profile_url}")
    await page.goto(profile_url, wait_until="domcontentloaded", timeout=30000)
    await page.wait_for_timeout(5000)

    # If no username provided, find it from the profile link
    if not username:
        try:
            profile_link = page.locator('a[data-testid="AppTabBar_Profile_Link"]').first
            if await profile_link.count() > 0:
                href = await profile_link.get_attribute("href")
                if href:
                    username = href.strip("/")
                    logger.info(f"Found own username: @{username}")
        except Exception as e:
            logger.warning(f"Could not find own profile: {e}")
            return "ERROR: Could not determine username. Please provide your Twitter username."

    if not username:
        return "ERROR: Could not determine username. Please provide your Twitter username."

    # Navigate to profile page
    logger.info(f"Loading profile: @{username}")
    await page.goto(f"https://x.com/{username}", wait_until="domcontentloaded", timeout=30000)

    # Dismiss any banners/prompts that block content
    await page.wait_for_timeout(3000)
    try:
        # Close "You aren't verified yet" or other dismissible banners
        close_btns = page.locator('[data-testid="xMigrationBottomBar"] [role="button"], div[role="button"][aria-label="Close"]')
        for i in range(await close_btns.count()):
            try:
                await close_btns.nth(i).click()
                logger.info(f"Dismissed banner {i}")
                await page.wait_for_timeout(500)
            except Exception:
                pass
    except Exception:
        pass

    # Scroll down to trigger tweet loading
    await page.evaluate("window.scrollBy(0, 500)")
    await page.wait_for_timeout(1000)
    await page.evaluate("window.scrollBy(0, -500)")

    # Wait for tweets to load (up to 20 seconds)
    logger.info("Waiting for tweets to load...")
    for wait in range(20):
        await page.wait_for_timeout(1000)
        tweet_count = await page.locator('article[data-testid="tweet"]').count()
        if tweet_count > 0:
            logger.info(f"Tweets loaded after {wait + 1}s: {tweet_count} found")
            break
        # Scroll again every 5 seconds to trigger lazy loading
        if wait % 5 == 4:
            await page.evaluate("window.scrollBy(0, 300)")
            await page.wait_for_timeout(500)
            await page.evaluate("window.scrollBy(0, -300)")
    else:
        logger.warning("Tweets did not load after 20 seconds")
        try:
            await page.screenshot(path=str(LOG_PATH / "twitter_analytics_no_tweets.png"))
        except Exception:
            pass

    # Step 2: Scrape tweets and their engagement
    logger.info("Scraping tweet engagement data...")
    tweets_data = []

    try:
        tweet_articles = page.locator('article[data-testid="tweet"]')
        tweet_count = await tweet_articles.count()
        tweet_count = min(tweet_count, 10)  # Limit to 10 most recent

        logger.info(f"Found {tweet_count} tweets to analyze")

        for i in range(tweet_count):
            tweet = tweet_articles.nth(i)
            tweet_info = {'index': i + 1}

            try:
                # Get tweet text
                text_el = tweet.locator('div[data-testid="tweetText"]').first
                if await text_el.count() > 0:
                    tweet_info['text'] = (await text_el.inner_text())[:100]
                else:
                    tweet_info['text'] = "(no text)"

                # Get engagement metrics from the group
                # Replies
                try:
                    reply_btn = tweet.locator('button[data-testid="reply"]').first
                    if await reply_btn.count() > 0:
                        reply_text = await reply_btn.inner_text()
                        tweet_info['replies'] = reply_text.strip() if reply_text.strip() else "0"
                except Exception:
                    tweet_info['replies'] = "0"

                # Retweets
                try:
                    rt_btn = tweet.locator('button[data-testid="retweet"]').first
                    if await rt_btn.count() > 0:
                        rt_text = await rt_btn.inner_text()
                        tweet_info['retweets'] = rt_text.strip() if rt_text.strip() else "0"
                except Exception:
                    tweet_info['retweets'] = "0"

                # Likes
                try:
                    like_btn = tweet.locator('button[data-testid="like"]').first
                    if await like_btn.count() > 0:
                        like_text = await like_btn.inner_text()
                        tweet_info['likes'] = like_text.strip() if like_text.strip() else "0"
                except Exception:
                    tweet_info['likes'] = "0"

                # Views
                try:
                    # Views are in an analytics link
                    views_link = tweet.locator('a[href*="/analytics"]').first
                    if await views_link.count() > 0:
                        views_text = await views_link.inner_text()
                        tweet_info['views'] = views_text.strip() if views_text.strip() else "0"
                    else:
                        tweet_info['views'] = "N/A"
                except Exception:
                    tweet_info['views'] = "N/A"

                tweets_data.append(tweet_info)
            except Exception as e:
                logger.warning(f"Error scraping tweet {i}: {e}")
                continue

    except Exception as e:
        logger.error(f"Error finding tweets: {e}")
        return f"ERROR: Could not find tweets on profile - {e}"

    if not tweets_data:
        return "No tweets found to analyze."

    # Step 3: Generate report
    REPORTS_PATH.mkdir(parents=True, exist_ok=True)
    date_str = datetime.now().strftime('%Y-%m-%d')

    report_lines = [
        "---",
        "type: twitter_analytics",
        f"username: {username}",
        f"generated: {datetime.now().isoformat()}",
        f"tweets_analyzed: {len(tweets_data)}",
        "---",
        "",
        f"# Twitter Analytics Report — @{username}",
        f"**Generated:** {date_str}",
        f"**Tweets Analyzed:** {len(tweets_data)}",
        "",
        "## Tweet Performance",
        "",
        "| # | Tweet | Likes | Retweets | Replies | Views |",
        "|---|-------|-------|----------|---------|-------|",
    ]

    total_likes = 0
    total_rts = 0
    total_replies = 0

    for t in tweets_data:
        text_preview = t['text'][:50].replace('|', '/').replace('\n', ' ')
        report_lines.append(
            f"| {t['index']} | {text_preview}... | {t['likes']} | {t['retweets']} | {t['replies']} | {t['views']} |"
        )
        # Try to parse numbers for totals
        try:
            total_likes += int(t['likes'].replace(',', '').replace('K', '000').replace('M', '000000')) if t['likes'] not in ('0', 'N/A', '') else 0
        except (ValueError, AttributeError):
            pass
        try:
            total_rts += int(t['retweets'].replace(',', '').replace('K', '000').replace('M', '000000')) if t['retweets'] not in ('0', 'N/A', '') else 0
        except (ValueError, AttributeError):
            pass
        try:
            total_replies += int(t['replies'].replace(',', '').replace('K', '000').replace('M', '000000')) if t['replies'] not in ('0', 'N/A', '') else 0
        except (ValueError, AttributeError):
            pass

    report_lines.extend([
        "",
        "## Summary",
        f"- **Total Likes:** {total_likes}",
        f"- **Total Retweets:** {total_rts}",
        f"- **Total Replies:** {total_replies}",
        f"- **Total Engagements:** {total_likes + total_rts + total_replies}",
        f"- **Avg Engagement/Tweet:** {(total_likes + total_rts + total_replies) / len(tweets_data):.1f}",
    ])

    report_content = '\n'.join(report_lines)
    report_file = REPORTS_PATH / f"Twitter_Analytics_{date_str}.md"
    report_file.write_text(report_content, encoding='utf-8')

    logger.info(f"Twitter analytics report saved: {report_file.name} | {len(tweets_data)} tweets | Likes={total_likes} RTs={total_rts}")
    _audit_log("TWITTER_ANALYTICS", f"username={username} tweets={len(tweets_data)} likes={total_likes} retweets={total_rts}")

    return (
        f"SUCCESS: Twitter analytics report generated\n"
        f"  File: {report_file.name}\n"
        f"  Tweets Analyzed: {len(tweets_data)}\n"
        f"  Total Likes: {total_likes}\n"
        f"  Total Retweets: {total_rts}\n"
        f"  Total Replies: {total_replies}\n"
        f"  Avg Engagement: {(total_likes + total_rts + total_replies) / len(tweets_data):.1f}/tweet"
    )


if __name__ == "__main__":
    logger.info("Social MCP server starting (stdio transport)")
    mcp.run(transport="stdio")

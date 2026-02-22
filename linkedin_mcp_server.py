"""
linkedin_mcp_server.py - MCP Server for LinkedIn Posting via Playwright

RESPONSIBILITIES:
- Exposes post_to_linkedin tool for publishing approved posts
- Uses Playwright to automate LinkedIn browser interaction
- Uses persistent browser profile so LinkedIn session stays logged in

BOUNDARIES (must NOT do):
- Handle LinkedIn credentials (session must already be logged in)
- Edit or modify post content
- Perform any LinkedIn action other than posting
- Post without an approved file

DESIGN:
- Runs as stdio MCP server, managed by Claude Code
- Persistent browser context at ~/.linkedin-mcp/browser-data/
- Reads markdown files from /LinkedIn/Approved/
- Moves posted files to /LinkedIn/Posted/
"""

import os
import re
import sys
import shutil
import logging
from pathlib import Path
from datetime import datetime

from mcp.server.fastmcp import FastMCP

# ─────────────────────────────────────────────────────────────
# Configuration
# ─────────────────────────────────────────────────────────────

PROJECT_ROOT = Path(__file__).parent
VAULT_PATH = PROJECT_ROOT / "AI_Employee_vault"
APPROVED_PATH = VAULT_PATH / "LinkedIn" / "Approved"
POSTED_PATH = VAULT_PATH / "LinkedIn" / "Posted"
LOG_PATH = VAULT_PATH / "Logs"

BROWSER_DATA_DIR = Path.home() / ".linkedin-mcp" / "browser-data"

# ─────────────────────────────────────────────────────────────
# Logging
# ─────────────────────────────────────────────────────────────

LOG_PATH.mkdir(parents=True, exist_ok=True)
log_file = LOG_PATH / f"linkedin_mcp_{datetime.now().strftime('%Y%m%d')}.log"

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s | %(levelname)s | LINKEDIN_MCP | %(message)s',
    handlers=[
        logging.FileHandler(log_file, encoding='utf-8'),
        logging.StreamHandler(sys.stderr)
    ]
)
logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────

def extract_post_content(filepath: Path) -> str:
    """Extract text under '## Post Content' from a markdown file."""
    content = filepath.read_text(encoding='utf-8')

    match = re.search(
        r'## Post Content\s*\n(.*?)(?=\n## |\n---|\Z)',
        content,
        re.DOTALL
    )

    if not match:
        raise ValueError("No '## Post Content' section found in file")

    post_text = match.group(1).strip()
    if not post_text:
        raise ValueError("Post content is empty")

    return post_text


# ─────────────────────────────────────────────────────────────
# MCP Server
# ─────────────────────────────────────────────────────────────

mcp = FastMCP("linkedin-post")


@mcp.tool()
async def post_to_linkedin(file_path: str) -> str:
    """Publish an approved LinkedIn post using the browser.

    Args:
        file_path: Absolute path to the approved markdown file in /LinkedIn/Approved/
    """
    filepath = Path(file_path)

    # ── Validate file ──────────────────────────────────────
    if not filepath.exists():
        return "ERROR: File not found: " + file_path

    if not str(filepath.resolve()).startswith(str(APPROVED_PATH.resolve())):
        return "ERROR: File is not in /LinkedIn/Approved/ folder. Refusing to post."

    # ── Extract content ────────────────────────────────────
    try:
        post_text = extract_post_content(filepath)
    except ValueError as e:
        return f"ERROR: {str(e)}"

    logger.info(f"Posting to LinkedIn | file={filepath.name} | length={len(post_text)} chars")

    # ── Launch browser and post ────────────────────────────
    try:
        from playwright.async_api import async_playwright

        BROWSER_DATA_DIR.mkdir(parents=True, exist_ok=True)

        async with async_playwright() as p:
            browser = await p.chromium.launch_persistent_context(
                user_data_dir=str(BROWSER_DATA_DIR),
                headless=False,
                args=['--disable-blink-features=AutomationControlled']
            )

            page = browser.pages[0] if browser.pages else await browser.new_page()

            # Step 1: Open LinkedIn feed
            await page.goto("https://www.linkedin.com/feed/", wait_until="domcontentloaded", timeout=30000)
            await page.wait_for_timeout(3000)

            # Step 2: Check if logged in
            if "login" in page.url.lower() or "signup" in page.url.lower():
                await browser.close()
                logger.error("AUTH_REQUIRED: Not logged into LinkedIn")
                return "ERROR: AUTH_REQUIRED - Please log into LinkedIn first using the linkedin_login tool."

            # Step 3: Click "Start a post"
            try:
                start_post_btn = page.locator('button:has-text("Start a post")').first
                await start_post_btn.wait_for(state="visible", timeout=10000)
                await start_post_btn.click()
                await page.wait_for_timeout(2000)
            except Exception:
                logger.error("EDITOR_NOT_FOUND: Could not find 'Start a post' button")
                await browser.close()
                return "ERROR: EDITOR_NOT_FOUND - Could not find 'Start a post' button on LinkedIn feed"

            # Step 4: Wait for post editor and type content
            try:
                editor = page.locator('div.ql-editor[contenteditable="true"]').first
                await editor.wait_for(state="visible", timeout=10000)
                await editor.click()
                await page.wait_for_timeout(500)

                # Type the post content
                await editor.fill(post_text)
                await page.wait_for_timeout(1000)

                # Verify text was entered
                editor_text = await editor.inner_text()
                if len(editor_text.strip()) < 10:
                    await browser.close()
                    return "ERROR: POST_FAILED - Text did not appear in editor"

            except Exception as e:
                logger.error(f"EDITOR_NOT_FOUND: Could not interact with post editor: {e}")
                await browser.close()
                return "ERROR: EDITOR_NOT_FOUND - Could not find or interact with post editor"

            # Step 5: Click "Post" button (inside the share modal)
            try:
                # Target the Post button inside the sharebox modal specifically
                post_btn = page.locator('div[data-test-modal-id="sharebox"] button.share-actions__primary-action')
                if await post_btn.count() == 0:
                    # Fallback: look for Post button inside the modal overlay
                    post_btn = page.locator('#artdeco-modal-outlet button:has-text("Post")').first
                await post_btn.wait_for(state="visible", timeout=10000)
                await post_btn.click()
                await page.wait_for_timeout(5000)
            except Exception as e:
                logger.error(f"POST_FAILED: Could not click Post button: {e}")
                await browser.close()
                return "ERROR: POST_FAILED - Could not click the Post button"

            await browser.close()

        # ── Move file to Posted ────────────────────────────
        POSTED_PATH.mkdir(parents=True, exist_ok=True)
        dest = POSTED_PATH / filepath.name
        shutil.move(str(filepath), str(dest))

        logger.info(f"SUCCESS: Posted to LinkedIn and moved to /Posted/ | file={filepath.name}")
        return f"SUCCESS: Posted to LinkedIn. File moved to /LinkedIn/Posted/{filepath.name}"

    except Exception as e:
        logger.error(f"POST_FAILED: Unexpected error: {e}")
        return f"ERROR: POST_FAILED - {str(e)}"


@mcp.tool()
async def linkedin_login() -> str:
    """Open LinkedIn in a browser so you can log in manually.
    The session will be saved for future posts.
    """
    try:
        from playwright.async_api import async_playwright

        BROWSER_DATA_DIR.mkdir(parents=True, exist_ok=True)

        logger.info("Opening LinkedIn for manual login...")

        async with async_playwright() as p:
            browser = await p.chromium.launch_persistent_context(
                user_data_dir=str(BROWSER_DATA_DIR),
                headless=False,
                args=['--disable-blink-features=AutomationControlled']
            )

            page = browser.pages[0] if browser.pages else await browser.new_page()
            await page.goto("https://www.linkedin.com/login", wait_until="domcontentloaded", timeout=30000)

            # Wait for user to log in (check for feed URL)
            logger.info("Waiting for user to complete login (5 minutes)...")
            try:
                await page.wait_for_url("**/feed/**", timeout=300000)
                logger.info("Login successful - session saved")
                await browser.close()
                return "SUCCESS: LinkedIn login saved. You can now use post_to_linkedin."
            except Exception:
                await browser.close()
                return "ERROR: Login timed out after 5 minutes. Try again."

    except Exception as e:
        logger.error(f"Login error: {e}")
        return f"ERROR: {str(e)}"


if __name__ == "__main__":
    logger.info("LinkedIn MCP server starting (stdio transport)")
    mcp.run(transport="stdio")

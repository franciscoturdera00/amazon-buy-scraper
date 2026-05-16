"""Playwright browser session management with stealth mode."""

import logging
import asyncio
from pathlib import Path
from playwright.async_api import async_playwright, BrowserContext

logger = logging.getLogger(__name__)


async def get_browser_context(profile_dir: str) -> BrowserContext:
    """Get or create a Playwright browser context with persistent profile.

    On first run (no profile exists), opens browser in headed mode so user
    can log in manually. The session is saved to the profile directory.

    Args:
        profile_dir: Path to persistent user data directory

    Returns:
        BrowserContext ready to use for scraping
    """
    profile_path = Path(profile_dir).expanduser()
    profile_path.mkdir(parents=True, exist_ok=True)

    playwright = await async_playwright().start()

    # Apply stealth patches before launching
    from playwright_stealth import stealth_async

    browser = await playwright.chromium.launch(
        headless=False,  # headed mode for first-time login
        args=[
            "--disable-blink-features=AutomationControlled",
        ],
    )

    context = await browser.new_context(
        user_data_dir=str(profile_path),
        viewport={"width": 1280, "height": 720},
        # Realistic user agent
        user_agent=(
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        ),
    )

    # Apply stealth patches
    await stealth_async(context)

    # Check if this is a fresh profile (no cookies yet)
    cookies = await context.cookies()
    if not cookies:
        logger.info("Fresh profile detected. Opening Amazon for manual login...")
        page = await context.new_page()
        try:
            await page.goto("https://www.amazon.com")
            logger.info(
                "Browser opened. Please log in to Amazon, then return to the terminal and press Enter."
            )
            # Wait for user to log in
            await asyncio.get_event_loop().run_in_executor(None, lambda: input("Press Enter after login: "))
            await asyncio.sleep(1)
        finally:
            await page.close()

    logger.info(f"Browser context ready (profile: {profile_path})")
    return context


async def close_browser_context(context: BrowserContext):
    """Close browser context and clean up."""
    try:
        await context.close()
        logger.debug("Browser context closed")
    except Exception as e:
        logger.error(f"Error closing browser context: {e}")

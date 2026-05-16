"""Price monitoring loop."""

import logging
import asyncio
import random
from playwright.async_api import BrowserContext, TimeoutError as PlaywrightTimeoutError

from .config import Config, Product
from .db import Database

logger = logging.getLogger(__name__)


def get_amazon_domain(region: str) -> str:
    """Get Amazon domain for region."""
    domains = {
        "US": "amazon.com",
        "UK": "amazon.co.uk",
        "DE": "amazon.de",
        "FR": "amazon.fr",
        "IT": "amazon.it",
        "ES": "amazon.es",
        "CA": "amazon.ca",
        "JP": "amazon.co.jp",
    }
    return domains.get(region, "amazon.com")


async def check_price(context: BrowserContext, product: Product) -> tuple[float, str] | None:
    """Check current price for a product.

    Args:
        context: BrowserContext to use
        product: Product to check

    Returns:
        Tuple of (price, currency) or None if unavailable
    """
    domain = get_amazon_domain(product.region)
    url = f"https://www.{domain}/dp/{product.asin}"

    try:
        page = await context.new_page()
        try:
            await asyncio.sleep(random.uniform(1, 3))  # realistic delay
            await page.goto(url, wait_until="networkidle", timeout=30000)

            # Check for "Currently unavailable"
            try:
                await page.wait_for_selector("text=Currently unavailable", timeout=2000)
                logger.warning(f"{product.asin}: Currently unavailable")
                return None
            except PlaywrightTimeoutError:
                pass  # Product is available

            # Extract price: look for .a-price-whole and .a-price-fraction
            try:
                # Try to find price container
                price_selector = "[data-a-color='price']"
                await page.wait_for_selector(price_selector, timeout=5000)

                price_text = await page.locator(price_selector).first.text_content()
                if not price_text:
                    logger.warning(f"{product.asin}: Could not extract price text")
                    return None

                # Parse price: strip currency symbols and parse number
                # Handle formats like "$29.99", "£19.99", "€25,99", etc.
                price_text = price_text.strip()
                # Remove common currency symbols and spaces
                for symbol in ["$", "£", "€", "¥", " "]:
                    price_text = price_text.replace(symbol, "")
                # Replace comma (European format) with dot
                price_text = price_text.replace(",", ".")

                # Extract numeric part
                numeric_part = ""
                for char in price_text:
                    if char.isdigit() or char == ".":
                        numeric_part += char

                if not numeric_part:
                    logger.warning(f"{product.asin}: Could not parse price from '{price_text}'")
                    return None

                price = float(numeric_part)
                currency = "USD" if product.region == "US" else "GBP" if product.region == "UK" else "EUR"

                logger.info(f"{product.asin} ({product.region}): ${price} {currency}")
                return (price, currency)

            except PlaywrightTimeoutError:
                logger.warning(f"{product.asin}: Could not find price element")
                return None

        finally:
            await page.close()

    except Exception as e:
        logger.error(f"Error checking price for {product.asin}: {type(e).__name__}")
        return None


async def monitor_prices(context: BrowserContext, config: Config, db: Database, run_once: bool = False):
    """Main monitoring loop.

    Args:
        context: BrowserContext to use
        config: Config object with products and settings
        db: Database instance
        run_once: If True, check prices once and return (no loop)
    """
    cycle = 0

    while True:
        cycle += 1
        logger.info(f"=== Price check cycle {cycle} ===")

        try:
            # Add all products to DB if not present
            for product in config.products:
                db.add_product(product.asin, product.region, product.max_price, product.name)

            # Check prices
            purchase_count = 0
            for product in config.products:
                price_result = await check_price(context, product)

                if price_result:
                    price, currency = price_result
                    db.log_price(product.asin, product.region, price, currency)

                    # Check if we should trigger a purchase
                    already_purchased = db.check_already_purchased(product.asin, product.region)
                    if already_purchased:
                        logger.info(f"{product.asin}: Already purchased, skipping")
                        continue

                    if price <= product.max_price:
                        logger.warning(
                            f"{product.asin}: Price {price} <= threshold {product.max_price}, triggering purchase"
                        )
                        if purchase_count < config.max_purchases_per_run:
                            # Import here to avoid circular dependency
                            from .buyer import attempt_buy

                            status = await attempt_buy(context, product, config, db)
                            if status == "success":
                                purchase_count += 1
                        else:
                            logger.info(f"Reached max purchases per run ({config.max_purchases_per_run})")

                await asyncio.sleep(random.uniform(1, 3))

            logger.info(f"Price check cycle {cycle} complete. Purchases: {purchase_count}")

            if run_once:
                break

            # Sleep before next cycle
            sleep_time = config.poll_interval_minutes * 60
            jitter = random.uniform(-config.poll_jitter_minutes * 60, config.poll_jitter_minutes * 60)
            sleep_time += jitter
            sleep_time = max(60, sleep_time)  # At least 1 minute

            logger.info(f"Sleeping for {sleep_time/60:.1f} minutes until next check...")
            await asyncio.sleep(sleep_time)

        except Exception as e:
            logger.error(f"Error in monitoring loop: {type(e).__name__}")
            if run_once:
                raise
            # Continue on error in loop mode
            await asyncio.sleep(60)

"""Purchase automation logic."""

import logging
import asyncio
import random
from playwright.async_api import BrowserContext, TimeoutError as PlaywrightTimeoutError

from .config import Config, Product
from .db import Database
from .monitor import get_amazon_domain

logger = logging.getLogger(__name__)


async def attempt_buy(context: BrowserContext, product: Product, config: Config, db: Database) -> str:
    """Attempt to purchase a product.

    Args:
        context: BrowserContext to use
        product: Product to purchase
        config: Config object with dry_run setting
        db: Database to log attempt

    Returns:
        Status: 'success', 'failed', 'skipped_already_bought', 'blocked', or 'dry_run'
    """
    domain = get_amazon_domain(product.region)
    url = f"https://www.{domain}/dp/{product.asin}"

    # Quick pre-check before opening browser (not atomic, but avoids unnecessary page loads)
    if db.check_already_purchased(product.asin, product.region):
        logger.info(f"{product.asin}: Already successfully purchased, skipping")
        return "skipped_already_bought"

    page = None
    try:
        page = await context.new_page()
        await asyncio.sleep(random.uniform(1, 3))

        logger.info(f"Starting purchase flow for {product.asin}...")
        await page.goto(url, wait_until="networkidle", timeout=30000)

        # Check for redirect to login
        if "/ap/signin" in page.url or "/gp/signin" in page.url:
            logger.error(f"{product.asin}: Redirected to login (session expired)")
            db.log_buy_attempt(product.asin, product.region, 0, "blocked", "Login required")
            return "blocked"

        # Get current price
        await asyncio.sleep(random.uniform(0.5, 1.5))
        try:
            price_selector = "[data-a-color='price']"
            await page.wait_for_selector(price_selector, timeout=5000)
            price_text = await page.locator(price_selector).first.text_content()
            price_text = price_text.strip()
            for symbol in ["$", "£", "€", "¥", " "]:
                price_text = price_text.replace(symbol, "")
            price_text = price_text.replace(",", ".")
            numeric_part = ""
            for char in price_text:
                if char.isdigit() or char == ".":
                    numeric_part += char
            current_price = float(numeric_part) if numeric_part else 0.0
        except Exception as e:
            logger.warning(f"Could not extract price: {e}")
            current_price = 0.0

        # Atomic reserve: prevents duplicate purchases from concurrent processes
        if not config.dry_run:
            if not db.try_reserve_purchase(product.asin, product.region, current_price):
                logger.info(f"{product.asin}: Purchase already reserved or completed by another process")
                return "skipped_already_bought"

        # Dry run check: stop before any cart/checkout actions
        if config.dry_run:
            logger.warning(f"{product.asin}: DRY RUN — would purchase at current price {current_price}")
            db.log_buy_attempt(product.asin, product.region, current_price, "dry_run", "Dry run - no cart actions taken")
            return "dry_run"

        # Try to click "Add to Cart"
        try:
            await asyncio.sleep(random.uniform(0.5, 1.5))
            add_to_cart_selectors = [
                "button[id='add-to-cart-button']",
                "input[value='Add to Cart']",
                "button:has-text('Add to Cart')",
            ]

            clicked = False
            for selector in add_to_cart_selectors:
                try:
                    button = page.locator(selector).first
                    await button.click(timeout=5000)
                    clicked = True
                    logger.info(f"{product.asin}: Clicked 'Add to Cart'")
                    break
                except (PlaywrightTimeoutError, Exception):
                    continue

            if not clicked:
                logger.error(f"{product.asin}: Could not find 'Add to Cart' button")
                db.log_buy_attempt(
                    product.asin, product.region, current_price, "failed", "Add to Cart button not found"
                )
                return "failed"

            await asyncio.sleep(random.uniform(1, 2))

            # Check if item went out of stock
            try:
                await page.wait_for_selector("text=out of stock", timeout=2000)
                logger.error(f"{product.asin}: Item went out of stock")
                db.log_buy_attempt(product.asin, product.region, current_price, "failed", "Out of stock")
                return "failed"
            except PlaywrightTimeoutError:
                pass  # Still in stock

            # Navigate to cart
            await asyncio.sleep(random.uniform(0.5, 1))
            try:
                await page.goto(f"https://www.{domain}/gp/cart/view.html", wait_until="networkidle", timeout=30000)
            except Exception as e:
                logger.warning(f"Could not navigate to cart: {e}")

            # Click "Proceed to checkout"
            await asyncio.sleep(random.uniform(0.5, 1.5))
            try:
                checkout_selectors = [
                    "button[id='checkout-button']",
                    "a[id='proceedToCheckout']",
                    "button:has-text('Proceed to checkout')",
                    "button:has-text('Proceed to Checkout')",
                ]

                clicked = False
                for selector in checkout_selectors:
                    try:
                        button = page.locator(selector).first
                        await button.click(timeout=5000)
                        clicked = True
                        logger.info(f"{product.asin}: Clicked 'Proceed to Checkout'")
                        break
                    except (PlaywrightTimeoutError, Exception):
                        continue

                if not clicked:
                    logger.error(f"{product.asin}: Could not find checkout button")
                    db.log_buy_attempt(
                        product.asin, product.region, current_price, "failed", "Checkout button not found"
                    )
                    return "failed"

                await asyncio.sleep(random.uniform(2, 4))

                # Handle potential login redirect
                if "/ap/signin" in page.url or "/gp/signin" in page.url:
                    logger.error(f"{product.asin}: Login required during checkout")
                    db.log_buy_attempt(product.asin, product.region, current_price, "blocked", "Login required")
                    return "blocked"

                # We should now be at checkout page
                # Try to reach the "Place Order" button area
                await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                await asyncio.sleep(random.uniform(1, 2))

                # Real mode: click "Place your order"
                place_order_selectors = [
                    "button[id='placeYourOrder']",
                    "button:has-text('Place your order')",
                    "button:has-text('Place Your Order')",
                ]

                clicked = False
                for selector in place_order_selectors:
                    try:
                        button = page.locator(selector).first
                        await button.click(timeout=5000)
                        clicked = True
                        logger.info(f"{product.asin}: Clicked 'Place your order'")
                        break
                    except (PlaywrightTimeoutError, Exception):
                        continue

                if not clicked:
                    logger.error(f"{product.asin}: Could not find 'Place your order' button")
                    db.log_buy_attempt(
                        product.asin, product.region, current_price, "failed", "Place order button not found"
                    )
                    return "failed"

                # Wait for confirmation
                await asyncio.sleep(random.uniform(2, 4))

                # Check for order confirmation
                try:
                    await page.wait_for_selector("text=Thank you|text=Order placed|text=Order confirmed", timeout=10000)
                    logger.info(f"{product.asin}: Order placed successfully!")
                    db.log_buy_attempt(product.asin, product.region, current_price, "success", "Order confirmed")
                    return "success"
                except PlaywrightTimeoutError:
                    logger.warning(f"{product.asin}: Could not confirm order completion")
                    db.log_buy_attempt(
                        product.asin, product.region, current_price, "failed", "Order confirmation not detected"
                    )
                    return "failed"

            except PlaywrightTimeoutError:
                logger.error(f"{product.asin}: Checkout flow timed out")
                db.log_buy_attempt(product.asin, product.region, current_price, "failed", "Checkout timeout")
                return "failed"

        except PlaywrightTimeoutError:
            logger.error(f"{product.asin}: Add to Cart timed out")
            db.log_buy_attempt(product.asin, product.region, current_price, "failed", "Add to Cart timeout")
            return "failed"

    except Exception as e:
        logger.error(f"Purchase attempt for {product.asin} failed: {type(e).__name__}")
        db.log_buy_attempt(product.asin, product.region, 0, "failed", f"Exception: {type(e).__name__}")
        return "failed"

    finally:
        if page:
            try:
                await page.close()
            except Exception as e:
                logger.debug(f"Error closing page: {e}")

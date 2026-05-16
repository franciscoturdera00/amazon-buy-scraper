#!/usr/bin/env python3
"""Amazon price monitor and auto-buyer CLI."""

import sys
import logging
import argparse
import asyncio
from pathlib import Path

from scraper.config import load_config
from scraper.db import Database
from scraper.browser import get_browser_context, close_browser_context
from scraper.monitor import monitor_prices

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler("scraper.log"),
        logging.StreamHandler(sys.stdout),
    ],
)

logger = logging.getLogger(__name__)


async def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(
        description="Amazon price monitor and auto-buyer",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python main.py --config config.toml                # Run monitor with config
  python main.py --config config.toml --once         # Single price check
  python main.py --config config.toml --dry-run      # Simulate purchases
  python main.py --check-login                       # Set up Amazon login
        """,
    )
    parser.add_argument("--config", default="config.toml", help="Path to TOML config file (default: config.toml)")
    parser.add_argument("--dry-run", action="store_true", help="Override config: simulate purchases without placing them")
    parser.add_argument("--once", action="store_true", help="Run one price check cycle and exit (no polling loop)")
    parser.add_argument("--check-login", action="store_true", help="Open browser to set up Amazon login, then exit")

    args = parser.parse_args()

    try:
        # Load config
        logger.info(f"Loading config from {args.config}...")
        config = load_config(args.config)

        # Override dry_run if requested
        if args.dry_run:
            logger.warning("DRY RUN MODE ENABLED - No purchases will be placed")
            config.dry_run = True

        # Initialize database
        db = Database("prices.db")

        # Get browser context
        logger.info("Initializing browser context...")
        context = await get_browser_context(str(config.profile_path))

        try:
            if args.check_login:
                logger.info("Login check mode: browser is open. Please log in to Amazon and press Enter.")
                input("Press Enter after login: ")
                logger.info("Login confirmed. You can now close the browser.")
            else:
                # Run monitoring
                await monitor_prices(context, config, db, run_once=args.once)

        finally:
            await close_browser_context(context)
            db.close()

        logger.info("Done.")

    except FileNotFoundError as e:
        logger.error(f"Configuration error: {e}")
        logger.error("Run: cp config.example.toml config.toml")
        sys.exit(1)
    except ValueError as e:
        logger.error(f"Configuration error: {e}")
        sys.exit(1)
    except KeyboardInterrupt:
        logger.info("Interrupted by user")
        sys.exit(0)
    except Exception as e:
        logger.error(f"Unexpected error: {e}", exc_info=True)
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())

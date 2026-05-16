"""Configuration loader and validator."""

import logging
import tomllib
from pathlib import Path
from dataclasses import dataclass
from typing import Optional

logger = logging.getLogger(__name__)


@dataclass
class Product:
    asin: str
    region: str
    max_price: float
    name: Optional[str] = None


@dataclass
class Config:
    poll_interval_minutes: int
    poll_jitter_minutes: int
    max_purchases_per_run: int
    dry_run: bool
    profile_dir: str
    products: list[Product]

    @property
    def profile_path(self) -> Path:
        """Expand and return profile directory path."""
        return Path(self.profile_dir).expanduser()


def load_config(config_path: str) -> Config:
    """Load and validate TOML config file.

    Args:
        config_path: Path to config.toml file

    Returns:
        Config object with all settings and products

    Raises:
        FileNotFoundError: Config file not found
        ValueError: Invalid config structure or values
    """
    path = Path(config_path)
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {config_path}")

    try:
        with open(path, "rb") as f:
            raw = tomllib.load(f)
    except Exception as e:
        raise ValueError(f"Failed to parse TOML: {e}") from e

    settings = raw.get("settings", {})
    if not settings:
        raise ValueError("No [settings] section found in config")

    # Validate required settings
    required = ["poll_interval_minutes", "poll_jitter_minutes", "max_purchases_per_run", "profile_dir"]
    for key in required:
        if key not in settings:
            raise ValueError(f"Missing required setting: {key}")

    # Load products
    products_raw = raw.get("products", [])
    if not products_raw:
        raise ValueError("No [[products]] sections found in config")

    products = []
    for p in products_raw:
        if "asin" not in p or "region" not in p or "max_price" not in p:
            raise ValueError("Each product must have asin, region, and max_price")
        products.append(
            Product(
                asin=p["asin"],
                region=p["region"],
                max_price=float(p["max_price"]),
                name=p.get("name"),
            )
        )

    config = Config(
        poll_interval_minutes=int(settings["poll_interval_minutes"]),
        poll_jitter_minutes=int(settings["poll_jitter_minutes"]),
        max_purchases_per_run=int(settings["max_purchases_per_run"]),
        dry_run=settings.get("dry_run", False),
        profile_dir=settings["profile_dir"],
        products=products,
    )

    logger.info(
        f"Loaded config: {len(products)} products, "
        f"poll_interval={config.poll_interval_minutes}min, "
        f"dry_run={config.dry_run}"
    )
    return config

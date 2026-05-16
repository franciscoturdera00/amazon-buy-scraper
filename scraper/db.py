"""SQLite database schema and helpers."""

import logging
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


class Database:
    """SQLite database for prices and purchase history."""

    def __init__(self, db_path: str = "prices.db"):
        self.db_path = Path(db_path)
        self.conn: Optional[sqlite3.Connection] = None
        self._init_db()

    def _init_db(self):
        """Initialize database and create tables if needed."""
        self.conn = sqlite3.connect(str(self.db_path))
        self.conn.row_factory = sqlite3.Row
        cursor = self.conn.cursor()

        # Products table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS products (
                asin TEXT NOT NULL,
                region TEXT NOT NULL,
                name TEXT,
                max_price REAL NOT NULL,
                added_at TEXT NOT NULL,
                PRIMARY KEY (asin, region)
            )
        """)

        # Price history table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS price_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                asin TEXT NOT NULL,
                region TEXT NOT NULL,
                price REAL NOT NULL,
                currency TEXT,
                checked_at TEXT NOT NULL,
                FOREIGN KEY (asin, region) REFERENCES products(asin, region)
            )
        """)

        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_price_history_asin_checked ON price_history(asin, checked_at)"
        )

        # Buy attempts table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS buy_attempts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                asin TEXT NOT NULL,
                region TEXT NOT NULL,
                price_at_attempt REAL NOT NULL,
                attempted_at TEXT NOT NULL,
                status TEXT NOT NULL,
                details TEXT,
                FOREIGN KEY (asin, region) REFERENCES products(asin, region)
            )
        """)

        cursor.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_buy_success ON buy_attempts(asin, region) "
            "WHERE status='success'"
        )

        self.conn.commit()
        logger.info(f"Database initialized: {self.db_path}")

    def add_product(self, asin: str, region: str, max_price: float, name: Optional[str] = None):
        """Add or update product in database."""
        try:
            cursor = self.conn.cursor()
            now = datetime.utcnow().isoformat()
            cursor.execute(
                """
                INSERT INTO products (asin, region, name, max_price, added_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(asin, region) DO UPDATE SET name=?, max_price=?
                """,
                (asin, region, name, max_price, now, name, max_price),
            )
            self.conn.commit()
            logger.debug(f"Product added: {asin} ({region}) max_price=${max_price}")
        except Exception as e:
            logger.error(f"Failed to add product {asin}: {type(e).__name__}")
            raise

    def log_price(self, asin: str, region: str, price: float, currency: str = "USD"):
        """Log price check to history."""
        try:
            cursor = self.conn.cursor()
            now = datetime.utcnow().isoformat()
            cursor.execute(
                """
                INSERT INTO price_history (asin, region, price, currency, checked_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (asin, region, price, currency, now),
            )
            self.conn.commit()
            logger.debug(f"Price logged: {asin} ({region}) ${price}")
        except Exception as e:
            logger.error(f"Failed to log price for {asin}: {type(e).__name__}")
            raise

    def get_latest_price(self, asin: str, region: str) -> Optional[float]:
        """Get most recent price check for product."""
        try:
            cursor = self.conn.cursor()
            cursor.execute(
                """
                SELECT price FROM price_history
                WHERE asin=? AND region=?
                ORDER BY checked_at DESC
                LIMIT 1
                """,
                (asin, region),
            )
            row = cursor.fetchone()
            return row["price"] if row else None
        except Exception as e:
            logger.error(f"Failed to get latest price for {asin}: {type(e).__name__}")
            return None

    def check_already_purchased(self, asin: str, region: str) -> bool:
        """Check if product was already successfully purchased."""
        try:
            cursor = self.conn.cursor()
            cursor.execute(
                "SELECT 1 FROM buy_attempts WHERE asin=? AND region=? AND status='success' LIMIT 1",
                (asin, region),
            )
            return cursor.fetchone() is not None
        except Exception as e:
            logger.error(f"Failed to check purchase history for {asin}: {type(e).__name__}")
            return False

    def try_reserve_purchase(self, asin: str, region: str, price: float) -> bool:
        """Atomically check-and-reserve a purchase slot. Returns True if reserved, False if already bought."""
        try:
            # Exclusive lock prevents concurrent processes from both passing the check
            self.conn.execute("BEGIN EXCLUSIVE")
            cursor = self.conn.cursor()
            cursor.execute(
                "SELECT 1 FROM buy_attempts WHERE asin=? AND region=? AND status='success' LIMIT 1",
                (asin, region),
            )
            if cursor.fetchone() is not None:
                self.conn.rollback()
                return False
            now = datetime.utcnow().isoformat()
            cursor.execute(
                "INSERT INTO buy_attempts (asin, region, price_at_attempt, attempted_at, status, details) VALUES (?, ?, ?, ?, 'pending', 'Reserved')",
                (asin, region, price, now),
            )
            self.conn.commit()
            return True
        except Exception as e:
            self.conn.rollback()
            logger.error(f"Failed to reserve purchase for {asin}: {type(e).__name__}")
            return False

    def log_buy_attempt(
        self, asin: str, region: str, price: float, status: str, details: Optional[str] = None
    ):
        """Log a purchase attempt."""
        try:
            cursor = self.conn.cursor()
            now = datetime.utcnow().isoformat()
            cursor.execute(
                """
                INSERT INTO buy_attempts (asin, region, price_at_attempt, attempted_at, status, details)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (asin, region, price, now, status, details),
            )
            self.conn.commit()
            logger.info(f"Buy attempt logged: {asin} ({region}) status={status}")
        except Exception as e:
            logger.error(f"Failed to log buy attempt for {asin}: {type(e).__name__}")
            raise

    def get_products(self) -> list[dict]:
        """Get all products from database."""
        try:
            cursor = self.conn.cursor()
            cursor.execute("SELECT asin, region, name, max_price FROM products ORDER BY asin")
            return [dict(row) for row in cursor.fetchall()]
        except Exception as e:
            logger.error(f"Failed to get products: {type(e).__name__}")
            return []

    def close(self):
        """Close database connection."""
        if self.conn:
            self.conn.close()
            logger.debug("Database connection closed")

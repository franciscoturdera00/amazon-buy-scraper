# Amazon Price Monitor & Auto-Buyer

A Python CLI tool that monitors Amazon product prices and automatically purchases items when they drop below your configured thresholds.

## Features

- **Multi-region support**: US, UK, Germany, France, Italy, Spain, Canada, Japan
- **Async price checking**: Efficient concurrent monitoring
- **Auto-purchase**: Automatically completes checkout when price drops
- **Dry-run mode**: Test your setup without placing real orders
- **Persistent session**: Saves login session across runs
- **Price history**: SQLite database tracks all price checks and purchases
- **Idempotent purchases**: Won't re-buy after first successful purchase
- **Realistic behavior**: Random delays, stealth headers to avoid detection

## Prerequisites

- Python 3.11 or higher
- macOS, Linux, or Windows
- An Amazon account with a saved payment method
- A credit card on file for purchase authorization

## Installation

1. Clone the repository:
```bash
git clone <repo-url>
cd amazon-buy-scraper
```

2. Install Python dependencies:
```bash
pip install -r requirements.txt
playwright install chromium
```

3. Copy and customize the config:
```bash
cp config.example.toml config.toml
# Edit config.toml with your target products and prices
```

## Configuration

Edit `config.toml`:

```toml
[settings]
poll_interval_minutes = 30      # How often to check prices
poll_jitter_minutes = 10        # Random variance in check timing
max_purchases_per_run = 3       # Max items to buy per cycle
dry_run = false                 # Set to true to test without purchasing
profile_dir = "~/.amazon-scraper-profile"  # Session storage location

[[products]]
asin = "B0C2XY3ZQ9"             # Amazon ASIN from product URL
region = "US"                   # US, UK, DE, FR, IT, ES, CA, JP
max_price = 29.99               # Purchase if current price <= this
name = "Fire TV Stick 4K"       # Optional label for logs
```

Get ASINs from Amazon product URLs:
- URL: `https://www.amazon.com/dp/B0C2XY3ZQ9/...`
- ASIN: `B0C2XY3ZQ9`

## First-Time Setup

1. Set up your Amazon login (required once):
```bash
python main.py --check-login
```

The browser will open. Log in to Amazon and complete any 2FA if prompted, then return to the terminal and press Enter.

2. Test with dry-run mode first:
```bash
python main.py --config config.toml --dry-run --once
```

This will check prices once and simulate the full checkout flow without placing any orders. You'll see logs like:
```
DRY RUN MODE - Would click 'Place your order' here
```

3. Once confident, run in real mode:
```bash
python main.py --config config.toml
```

## Usage

### Daily Monitoring
```bash
# Run the monitor (polls every 30 min ± jitter, purchases when price drops)
python main.py --config config.toml
```

### Single Price Check
```bash
# Check prices once and exit (no polling loop)
python main.py --config config.toml --once
```

### Dry Run (Simulate)
```bash
# Test purchase flow without placing actual orders
python main.py --config config.toml --dry-run
```

### Re-login if Session Expired
```bash
python main.py --check-login
```

## How It Works

### Monitoring Loop
1. Check all configured products on Amazon
2. Log price to SQLite database
3. If price <= threshold AND not already purchased: trigger auto-buy
4. Sleep for `poll_interval ± jitter` minutes
5. Repeat

### Purchase Flow
1. Navigate to product page
2. Click "Add to Cart"
3. Proceed to checkout
4. In **dry-run mode**: stop here (log "would have purchased")
5. In **real mode**: click "Place your order" to finalize purchase
6. Log result to database

### Idempotency
Once a product is successfully purchased, it's marked in the database. Future price drops won't re-trigger a purchase. To reset (e.g., if purchase failed or you want to try again):

```sql
-- Remove purchase record to allow re-purchase
sqlite3 prices.db "DELETE FROM buy_attempts WHERE asin='B0C2XY3ZQ9' AND status='success'"
```

## Database

SQLite database (`prices.db`) contains three tables:

- **products**: Configured items and thresholds
- **price_history**: All price checks with timestamps
- **buy_attempts**: Purchase logs with status and timestamps

Check price history:
```bash
sqlite3 prices.db "SELECT * FROM price_history ORDER BY checked_at DESC LIMIT 10"
```

Check purchase attempts:
```bash
sqlite3 prices.db "SELECT * FROM buy_attempts"
```

## Logging

Logs are written to both `scraper.log` and stdout:

```
2026-05-16 14:23:45,123 - scraper.monitor - INFO - B0C2XY3ZQ9 (US): $25.99 USD
2026-05-16 14:23:45,456 - scraper.monitor - WARNING - B0C2XY3ZQ9: Price 25.99 <= threshold 29.99, triggering purchase
2026-05-16 14:24:12,789 - scraper.buyer - INFO - Starting purchase flow for B0C2XY3ZQ9...
2026-05-16 14:24:45,012 - scraper.buyer - INFO - Order placed successfully!
```

## Important Warnings

### Amazon Terms of Service
This tool automates purchases on Amazon. While normal price monitoring is allowed, automated purchasing may violate Amazon's Terms of Service. **Use at your own risk.**

### Account Safety
- **Never share your `~/.amazon-scraper-profile` directory** — it contains your authenticated session
- Keep `config.toml` private (has your personal price thresholds)
- Monitor `scraper.log` for suspicious activity
- If your account is suspended, you may not be able to recover it

### Best Practices
- Test with `--dry-run` first
- Start with `--once` mode to verify behavior before continuous monitoring
- Monitor logs frequently during initial runs
- Set conservative price thresholds to avoid accidental purchases
- Keep max_purchases_per_run low (3 is the default)
- Use realistic poll intervals (30 min or longer)

### Limitations
- Cannot handle 2FA during checkout (must be already logged in)
- CAPTCHA challenges will block the purchase (logged as 'blocked')
- Works best on products with standard Amazon checkout
- Regional differences in Amazon UI may cause failures
- Login session may expire (re-run `--check-login` if needed)

## Troubleshooting

### "Login required" Error
```bash
python main.py --check-login
# Log in again, then retry
```

### Price Not Extracted
Check the logs for details. Amazon's HTML structure may have changed. File an issue with the product ASIN and region.

### Purchases Blocked
If you see `status='blocked'` in the database:
- CAPTCHA encountered (Amazon detected automation)
- Login session expired
- Payment method rejected

Wait a few hours or days before retrying, or use a different payment method.

### Cannot Reset Purchases
```bash
sqlite3 prices.db "UPDATE buy_attempts SET status='failed' WHERE status='success' AND asin='B0C2XY3ZQ9'"
# Next price drop will trigger purchase again
```

## Development

Run tests:
```bash
pytest tests/
```

Code structure:
- `main.py`: CLI entrypoint
- `scraper/config.py`: Load and validate TOML config
- `scraper/db.py`: SQLite schema and helpers
- `scraper/browser.py`: Playwright session with stealth patches
- `scraper/monitor.py`: Price-checking loop
- `scraper/buyer.py`: Purchase automation logic

## License

MIT

## Support

For issues, check `scraper.log` first. Common problems:
- Missing `config.toml` — run `cp config.example.toml config.toml`
- Playwright not installed — run `playwright install chromium`
- Login expired — run `python main.py --check-login`
- Database locked — close other instances and delete `.db-wal` files

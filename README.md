# Amazon Price Monitor & Auto-Buyer

A Python CLI tool that monitors Amazon product prices and automatically purchases items when they drop below your configured thresholds.

> **Warning:** Automated purchasing may violate Amazon's Terms of Service and can result in account suspension. Use at your own risk. See [Warnings](#warnings) below.

## Features

- Config-driven: ASIN + per-product max price threshold
- Monitors prices on a jittered interval (default 30 min)
- Auto-purchases via full Playwright-driven checkout when price drops
- Dry-run mode: simulates the flow, exits before Add to Cart — safe for testing
- Persistent browser session: log in once, cookies reused across runs
- SQLite price history and purchase log
- Idempotent: won't re-buy a product already successfully purchased
- Hard cap on purchases per run

## Prerequisites

- **Python 3.11 or higher** (uses `tomllib` from stdlib, requires 3.11+)
  - Check: `python3 --version`
- macOS, Linux, or Windows
- An Amazon account with a saved default payment method and shipping address (required for 1-click checkout to work)
- `sqlite3` CLI for inspecting data (optional; ships with most systems)

## Installation

1. Clone the repo:
   ```bash
   git clone https://github.com/franciscoturdera00/amazon-buy-scraper.git
   cd amazon-buy-scraper
   ```

2. Create and activate a virtual environment (recommended):
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate      # macOS / Linux
   .venv\Scripts\activate.bat     # Windows
   ```

3. Install Python dependencies:
   ```bash
   pip install -r requirements.txt
   ```

4. Install the Chromium browser used by Playwright:
   ```bash
   playwright install chromium
   ```

## Configuration

Copy the example config and edit it:
```bash
cp config.example.toml config.toml
```

`config.toml` is gitignored — it won't be committed.

### Full field reference

```toml
[settings]
poll_interval_minutes = 30   # Base interval between price checks (integer, minutes)
poll_jitter_minutes = 10     # Random ± variance added to each interval (prevents fixed cadence)
max_purchases_per_run = 3    # Hard cap: at most this many purchases per monitoring cycle
dry_run = false              # true = simulate, exit before Add to Cart; false = real purchases
profile_dir = "~/.amazon-scraper-profile"  # Where Playwright stores your login session

[[products]]
asin = "B0C2XY3ZQ9"    # Amazon product ID — extract from URL: amazon.com/dp/<ASIN>
region = "US"          # Marketplace: US, UK, DE, FR, IT, ES, CA, JP
max_price = 29.99      # Buy when observed price <= this value (in the marketplace's currency)
name = "Fire TV Stick" # Optional label used in logs (no effect on behavior)

# Add more [[products]] blocks for additional items
```

**Finding an ASIN:** Look at any Amazon product URL — the ASIN is the 10-character string after `/dp/`:
```
https://www.amazon.com/dp/B0C2XY3ZQ9/ref=...
                              ^^^^^^^^^^
                              ASIN = B0C2XY3ZQ9
```

**`max_price` currency:** Matches the marketplace — USD for US, GBP for UK, EUR for DE/FR/IT/ES, CAD for CA, JPY for JP.

## First-time login setup

The script uses a Playwright-managed browser profile stored at `profile_dir` (default `~/.amazon-scraper-profile`). You log in once interactively; the session persists across future runs.

```bash
python main.py --check-login
```

What happens:
1. A Chromium window opens to `amazon.com`
2. Log into your Amazon account (complete 2FA if prompted)
3. Return to the terminal and press Enter
4. The session is saved to `~/.amazon-scraper-profile/` (gitignored)

**Never share or commit the `profile_dir` — it contains your authenticated session.**

## Running

### Step 1: Dry run (always do this first)

```bash
python main.py --config config.toml --dry-run --once
```

This checks prices once for all configured products and, if any are at or below threshold, runs the buy flow up to — but not including — "Add to Cart". Nothing is added to your cart. You'll see a log line like:
```
WARNING - B0C2XY3ZQ9: DRY RUN — would purchase at current price 25.99
```

### Step 2: Continuous monitoring

```bash
python main.py --config config.toml
```

Polls prices on the configured interval. Purchases automatically when price <= threshold. Stop with `Ctrl+C` — safe to interrupt between cycles; the next run resumes from scratch (idempotency prevents duplicate purchases).

### Other modes

| Command | Behaviour |
|---|---|
| `python main.py --config config.toml --once` | Check prices once and exit, no polling loop |
| `python main.py --config config.toml --dry-run` | Continuous monitoring but never purchase |
| `python main.py --check-login` | Re-run the login flow to refresh the session |

`--dry-run` on the command line overrides `dry_run = false` in config.

## How it works

### Monitoring loop

1. For each configured product, navigate to `amazon.com/dp/<ASIN>` (or the regional equivalent)
2. Extract the current price
3. Log it to SQLite
4. If price ≤ max_price AND product not already purchased AND purchase cap not reached: trigger buy flow
5. Sleep `poll_interval ± jitter` minutes
6. Repeat

### Buy flow

| Step | dry_run = true | dry_run = false |
|---|---|---|
| Navigate to product page | yes | yes |
| Extract current price | yes | yes |
| **Exit here (dry run)** | **yes — returns "dry_run"** | — |
| Click "Add to Cart" | — | yes |
| Navigate to cart | — | yes |
| Click "Proceed to checkout" | — | yes |
| Click "Place your order" | — | yes |
| Log outcome to database | yes | yes |

### Idempotency

Before purchasing, the script atomically checks the database for an existing `status='success'` record for that `(asin, region)`. If found, it skips. This uses a `BEGIN EXCLUSIVE` SQLite transaction, so it's safe even if two instances run simultaneously.

Once a product is purchased, it stays skipped until you manually remove the record (see [Reset a purchased product](#reset-a-purchased-product) below).

## Logs and data

**Logs:** Written to both stdout and `scraper.log` (in the current directory, gitignored).

```
2026-05-16 14:23:45 INFO  B0C2XY3ZQ9 (US): $25.99 USD
2026-05-16 14:23:45 WARNING B0C2XY3ZQ9: Price 25.99 <= threshold 29.99, triggering purchase
2026-05-16 14:24:45 INFO  B0C2XY3ZQ9: Order placed successfully!
```

**Database:** `prices.db` in the current working directory (gitignored). Three tables:

| Table | Contents |
|---|---|
| `products` | Configured items and thresholds |
| `price_history` | Every price check with timestamp |
| `buy_attempts` | Every purchase attempt with status and timestamp |

### Inspect price history

```bash
sqlite3 prices.db "SELECT asin, price, currency, checked_at FROM price_history ORDER BY checked_at DESC LIMIT 20"
```

### Inspect purchase attempts

```bash
sqlite3 prices.db "SELECT asin, region, price_at_attempt, attempted_at, status FROM buy_attempts"
```

### Reset a purchased product

To allow a product to be purchased again (e.g., after a refund):
```bash
sqlite3 prices.db "DELETE FROM buy_attempts WHERE asin='B0C2XY3ZQ9' AND region='US' AND status='success'"
```

### Clear all data and start fresh

```bash
rm prices.db
```
The database is recreated automatically on next run.

## Troubleshooting

### "Login required" in logs

The session expired. Re-run the login setup:
```bash
python main.py --check-login
```

### Price not extracted

Amazon's HTML structure may have changed. Check the logs for the ASIN and region, then open that product page manually to confirm it's accessible. If the product page shows a CAPTCHA, the session may need refreshing.

### `status='blocked'` in buy_attempts

Amazon detected the automation. This typically means:
- CAPTCHA on the checkout page
- Login session expired mid-checkout
- Payment method issue

Wait several hours before retrying. Run `--check-login` to refresh the session.

### Database locked

Only one instance should run at a time. If a previous run was killed mid-write:
```bash
rm -f prices.db-wal prices.db-shm
```

### Windows: `playwright install` fails

Run the command prompt as Administrator, or install manually:
```bash
python -m playwright install chromium
```

### Session stored in unexpected location

The profile is stored at the path set in `profile_dir` in your `config.toml`. Default is `~/.amazon-scraper-profile` (expands to `C:\Users\<you>\.amazon-scraper-profile` on Windows). To move it, update `profile_dir` and move the directory.

## Warnings

### Amazon Terms of Service

Automated purchasing on Amazon is not explicitly permitted and may violate the [Amazon Conditions of Use](https://www.amazon.com/gp/help/customer/display.html?nodeId=508088). Amazon may suspend or permanently close accounts found to be using automation tools.

**This software is provided for educational purposes. Use entirely at your own risk.**

### Account safety

- **Never commit or share your `profile_dir`** — it contains your full authenticated session. Anyone with that directory can make purchases on your account.
- Keep `config.toml` private (gitignored by default).
- Set conservative thresholds. A misconfigured `max_price` can trigger unintended purchases.
- Keep `max_purchases_per_run` low and monitor `scraper.log` during initial runs.

### No 2FA during checkout

2FA is only supported during the initial `--check-login` step. If Amazon requires additional verification mid-checkout, the buy attempt will log as `blocked`.

## Project structure

```
main.py                  CLI entrypoint
scraper/
  config.py              Load and validate config.toml
  db.py                  SQLite schema and helpers
  browser.py             Playwright session management
  monitor.py             Price-checking loop
  buyer.py               Purchase automation
config.example.toml      Config template (copy to config.toml)
requirements.txt         Python dependencies
```

## License

MIT

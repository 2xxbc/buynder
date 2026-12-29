# Buynder — Pokémon Card Market Tracker

**Live at [buyndermarket.com](https://buyndermarket.com)**

A full-stack web app for Pokémon card prices: look up what a card is worth, track your collection, and see your profit or loss. I built it from scratch and self-host it on a home server, and a few friends have tested it and played around with it.

## What it does

**Prices**
- **Market search.** Search by card name, set words ("absol ex magma") or card number ("173/167"), with more pages of results.
- **Honest prices by condition.** Near Mint through Damaged, from TCGplayer and eBay sales. A price only counts if there was a real sale in the last 30 days. Thin data gets a "Low data" label instead of a made-up number, and prices show their sale count.
- **Graded prices.** PSA, CGC, BGS and more, from eBay sales.
- **Recent sales and price history** on card pages.
- **Sets and sealed products.** Browse every tracked set card by card, and look up booster boxes, bundles and tins.
- **Trending and weekly article.** Biggest movers, most-sold cards, a set on the home page, and a Saturday article on the week's biggest gains and drops, written by plain code from the site's own numbers.

**Your cards**
- **Collection, sold history and portfolio.** Log condition, quantity and price paid (cards or sealed products), record sales, and see realized and unrealized profit and loss. Add several cards in a row without leaving the page.
- **Watchlist, trade log and share links.** Show your collection or watchlist through a private link that you can limit and switch off.
- **Friends and trade offers.** Add a friend by invite link or username, see what they choose to share, and send each other trade offers.

**Camera**
- **Card scanner.** Point your camera at a card or upload a photo. The server compares the picture with reference pictures (a DINOv2 image model) and reads the printed text (Tesseract OCR), including graded slab labels and sealed boxes. When it isn't sure, you pick.
- **Grade check.** Photograph the front and back and get an **estimated** grade for centering, corners, edges and surface. It is an estimate from photos, not an official grade, and Buynder is not affiliated with PSA or any grading company. You can save the numbers and compare them with the real grade later.

**Accounts**
- Installable on a phone like an app.
- Welcome email with address confirmation, a notice when a new device signs in, password reset by email, and "Delete my account".

Behind the scenes:
- **Nightly market sweep.** A 3 AM job refreshes prices for more than 40,000 cards across the tracked English sets, within the data API's daily request budget.
- **Ops agents and status board.** Small Python jobs check for broken card images and odd-looking prices, and send a daily report to a private Discord channel. Plain code collects the numbers. Where a short written summary helps, an AI API (Claude) writes it. A read-only status board (home network only) shows each job's last run on a TV.
- **Security basics.** Passwords are stored as bcrypt hashes, login and other sensitive actions are rate limited, emailed links expire and work once, uploaded photos are checked before use, the site sends security headers, and daily limits make it hard to copy the whole price list.

## Tech stack

**Frontend:** React 19, Vite 8, Tailwind CSS v4, React Router 7, Chart.js
**Backend:** Python 3.12, Flask, Gunicorn, Flask-Login, Flask-Limiter
**Image work:** Pillow, Tesseract OCR, NumPy and ONNX Runtime (in a small separate local service)
**Database:** MySQL 8 (base schema in `db/schema.sql`, changes in `db/migrations/`)
**Data:** PokeTrace API (cards, prices, sales, images), TCGCSV (TCGplayer market prices and sealed products)
**Infrastructure:** Self-hosted Ubuntu server. Caddy serves the built frontend, systemd runs the services, and a Cloudflare Tunnel exposes the site without opening any ports. Email goes through Resend. Nightly database backups.

## Architecture notes

- The API runs under Gunicorn as a systemd service. Caddy serves the static build and passes `/api/*` to it, so the login cookie stays first-party.
- The login cookie is HTTPS-only for public visitors and plain for testing on the home network, decided per request.
- The picture service answers only on the server itself. If it is stopped, the scanner falls back to reading text and Grade check says it is unavailable.
- A second API copy on port 5051 auto-reloads for development, so code changes are tried before they go live.
- Deploys are one script (`scripts/deploy.sh`): it refuses unless the tree is clean on `master`, tags the release, builds, restarts and health-checks, and prints how to roll back.
- Card prices are cached in MySQL by the nightly sweep, so pages don't hit the pricing API on every view.

## Running it locally

You need Python 3.12, Node 20.19 or newer, MySQL 8, Tesseract (`sudo apt install tesseract-ocr`, for the scanner) and a [PokeTrace](https://poketrace.com) API key.

**Database.** Load the base schema, then every change file in order.
```bash
mysql -u root -p -e "CREATE DATABASE pokemarket; CREATE USER 'buynder'@'localhost' IDENTIFIED BY 'change-me'; GRANT ALL ON pokemarket.* TO 'buynder'@'localhost';"
mysql -u buynder -p pokemarket < db/schema.sql
cat db/migrations/*.sql | mysql --force -u buynder -p pokemarket
```
On a fresh database the last command reports "Duplicate column name" and "Duplicate key name" for `last_seen`. Those two are expected (`--force` carries on past them); any other error is not.

**Backend**
```bash
python3 -m venv venv
venv/bin/pip install -r requirements.txt
cp .env.example .env          # fill in your DB login, a SECRET_KEY and your PokeTrace key
./scripts/dev-api.sh          # the API on port 5051, reloads when app.py changes
```
Email (password reset and account emails) stays off until you add a Resend key (`RESEND_API_KEY`) to `.env`.

**Cards and prices**
```bash
venv/bin/python load_all_sets.py                                           # lists the sets PokeTrace has, writes nothing
venv/bin/python load_all_sets.py --apply --add my_sets.txt                 # track yours: one set slug per line
venv/bin/python sync_market.py                                             # first sweep (uses PokeTrace requests)
venv/bin/python tcgcsv_sync.py --apply                                     # TCGplayer market prices
venv/bin/python load_sealed.py --apply                                     # sealed products
```

**Frontend**
```bash
cd frontend
npm install
npm run dev                   # http://localhost:5173, this computer only
npm run dev:lan               # or: also reachable from a phone on your network
```

**Picture service** (needed for Grade check and picture matching; runs in its own environment)
```bash
python3 -m venv ~/buynder-ml/venv
~/buynder-ml/venv/bin/pip install numpy pillow onnxruntime
~/buynder-ml/venv/bin/python ml/service.py
```
Picture matching also needs a DINOv2-small ONNX model at `~/buynder-ml/models/dinov2-small.onnx` and an index of reference pictures, built with `ml/fetch_references.py` and `ml/build_index.py`.

## Tests

```bash
venv/bin/python -m unittest discover -s tests          # backend; database tests start their own throwaway MySQL
(cd ml && ~/buynder-ml/venv/bin/python -m unittest test_grading)   # grading measurements, on pictures drawn in code
(cd frontend && npm run lint)
```
`tests/browser/` holds Playwright checks that click through the site (see `tests/browser/run.py` for setup).

## Screenshots

These come from a practice copy with invented cards, prices and a made-up account.

![Market home](screenshots/home.jpg)
![Card page with prices by condition](screenshots/card-page.jpg)
![Collection with profit and loss](screenshots/collection.jpg)
![A set, card by card](screenshots/sets.jpg)
![Grade check result for a test card](screenshots/grade-check.jpg)

<img src="screenshots/phone.jpg" alt="Portfolio on a phone" width="300" />

---

Built by [Daevon Wing](https://github.com/2xxbc)

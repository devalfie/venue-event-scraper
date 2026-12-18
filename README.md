# Venue Event Scraper

**Collects upcoming events from 30+ arena and theatre websites, filters out the junk, and publishes clean data through a REST API and subscribable calendar feeds.**

[**▶ Try the review screen demo**](https://devalfie.github.io/venue-scraper-demo/) · runs in the browser with fictional sample events

---

## The problem

Every venue publishes its "What's on" page differently. Some embed tidy schema.org data, some render everything with JavaScript, and many mix real events with navigation links, gift-voucher promos and "accessibility information" cards that look like events to a naive scraper. This project turns that mess into one trustworthy, de-duplicated dataset.

## How it works

```text
venue list ─▶ fetch (aiohttp, async, bounded concurrency)
                │   └─ bot wall or empty JS shell? ─▶ Playwright headless Chromium fallback
                ▼
        extract: schema.org JSON-LD first ─▶ venue plugin ─▶ generic HTML heuristics
                ▼
        quality gates: junk phrases, navigation links, malformed dates, non-event URLs
                ▼
        confidence score 0.0–1.0 ─┬─ ≥ 0.75 auto-approved
                                  ├─ ≥ 0.40 held for human review
                                  └─ below  rejected
                ▼
        de-duplicate ─▶ SQLite (source of truth) ─▶ FastAPI: /events /venues /health
                                                  ─▶ ICS calendars, per venue or combined
```

## Highlights

- **Async scraping** with `aiohttp` and configurable concurrency. Slow or failing venues degrade gracefully instead of stalling the run.
- **Layered extraction:** structured data first, then site-specific plugins (a small registry you can extend), then a generic heuristic scraper.
- **Confidence scoring and a review queue** so a person only checks the uncertain events. Approve or reject in the browser and the decision is written back to SQLite.
- **Calendar feeds:** `.ics` output, combined or per venue, that you can subscribe to in Google Calendar or Outlook.
- **Operational tooling:** a `/health` endpoint that reports stale data, confidence recalculation, recovery of wrongly rejected events, and a data-quality analyser.
- **Docker Compose stack:** a scheduled scraper and the API share a named volume, and the API key is required in Docker.
- **91 automated tests** covering extraction regressions, confidence scoring, plugins, the review queue, recovery and the CLI.

## Quick start

### Docker

```bash
git clone https://github.com/devalfie/venue-event-scraper.git
cd venue-event-scraper
docker compose build
API_KEY=change-me docker compose up -d
docker compose run --rm scraper     # run a scrape now
```

Then open <http://localhost:8000/> for the review screen, or try:

| Endpoint | Returns |
| --- | --- |
| `/health` | Run status, event count, data freshness |
| `/venues` | Venues and their event counts |
| `/events` | Events as JSON |
| `/calendar.ics` | All events as a calendar feed |
| `/calendar/{venue}.ics` | One venue's calendar |

### Local Python

```bash
python maintenance/install_dependencies.py --mode all
python main.py      # scrape once
python api.py       # serve the API and review screen
python -m pytest    # run the tests
```

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `OUTPUT_DIR` | `data/` | Where the SQLite database lives |
| `SCRAPER_CONCURRENCY` | `8` | Venues fetched in parallel |
| `SCRAPE_INTERVAL_HOURS` | `6` | Schedule for `scrape_runner.py` |
| `MAX_DATA_AGE_HOURS` | `24` | When `/health` reports stale data |
| `API_KEY` | none | Required for the Docker API |
| `API_HOST` / `API_PORT` | `127.0.0.1` / `8000` | API binding |

## Project layout

| Path | Purpose |
| --- | --- |
| `scraper/` | Fetching, extraction, plugins, confidence scoring, review queue, SQLite access |
| `api.py` | FastAPI service and calendar feeds |
| `main.py`, `scrape_runner.py` | One-off and scheduled scrape entry points |
| `data/htmlview/` | The browser review screen |
| `maintenance/`, `tools/` | Recovery, re-scoring and data-quality scripts |
| `docs/` | [Event flow](docs/EVENT_FLOW.md), [maintenance](docs/MAINTENANCE.md), [database](docs/DATABASE_MAINTENANCE.md), [troubleshooting](docs/TROUBLESHOOTING.md) and [Docker](docs/DOCKER.md) guides |
| `tests/` | pytest suite |

## Responsible scraping

The scraper only reads public listings pages, sends a normal browser user agent, limits concurrency, and is scheduled every few hours rather than hammering sites. Check each venue's terms before running it at scale.

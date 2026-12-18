# Docker Setup for Venue Data Scraper

This project includes a Docker Compose stack for the scraper and API.

## Build

```bash
docker compose build
```

## Start the stack

```bash
docker compose up -d
```

## Services

- `scraper`
  - Runs `scrape_runner.py`
  - Periodically refreshes venue scrape output
  - Writes SQLite data into the shared `venue_data` volume
- `api`
  - Serves the FastAPI endpoints
  - Reads SQLite data from `venue_data`
  - Serves the review interface at `/`

## API Endpoints

- `GET /health`
- `GET /venues`
- `GET /events`
- `GET /calendar.ics`
- `GET /calendar/{venue_slug}.ics`

## Environment variables

The Docker stack supports these environment variables:

- `OUTPUT_DIR` — output directory inside containers (`/app/data` by default)
- `API_KEY` — header API key required for `/venues`, `/events`, and calendar endpoints
- `API_HOST` — host for the FastAPI service
- `API_PORT` — port for the FastAPI service
- `SCRAPER_CONCURRENCY` — scrape concurrency for venue processing
- `SCRAPE_INTERVAL_HOURS` — interval in hours between scheduled scrapes
- `MAX_DATA_AGE_HOURS` — maximum acceptable age of generated data before health becomes degraded

## Healthchecks

- `scraper` checks for `venue_events.db` in `OUTPUT_DIR`
- `api` checks the `/health` endpoint

## Logs

```bash
docker compose logs -f scraper
```

```bash
docker compose logs -f api
```

## Manual scrape

Run a single scraper execution without restarting the stack:

```bash
docker compose run --rm scraper
```

## Notes

- The scraper and API share data through the `venue_data` named volume.
- The API expects `venue_events.db` to exist in the shared volume.

# Troubleshooting

## Start with these checks

1. Check `GET /health` or `Invoke-RestMethod http://127.0.0.1:8000/health`.
2. Confirm `OUTPUT_DIR` is the directory expected by both scraper and API.
3. Confirm `venue_events.db` exists and passes `PRAGMA integrity_check`.
4. Check the latest scraper logs and `scrape_runs` row.
5. Run a manual scrape with a small venue filter if possible.

## API reports degraded

Inspect these fields:

- `status_text=failed`: the last scrape failed.
- `status_text=partial`: some venue fetches failed.
- `last_run_success=false`: the latest persistence attempt was unsuccessful.
- `fetch_errors>0`: inspect venue-specific logs and coverage reports.
- `data_available=false`: the current SQLite event snapshot is empty.
- Old `last_scraped`: check the scheduler, container status, and shared volume.

Commands:

```powershell
docker compose ps
docker compose logs --tail 200 scraper
docker compose run --rm scraper
```

## API returns no events

Check whether the API and scraper point at the same data directory:

```powershell
python -c "from config import SETTINGS; print(SETTINGS.output_dir)"
```

Then check the SQLite database count. If it is empty, inspect the scraper logs and database state. Do not delete and recreate the database until a backup has been made.

## Review queue is empty or stale

The review queue is calculated from SQLite events whose `review_status` is `pending`. Check the status counts directly. The API review queue endpoint must use the same `OUTPUT_DIR` as the scraper.

```powershell
sqlite3 data/venue_events.db "SELECT review_status, count(*) FROM events GROUP BY review_status;"
python -m pytest tests/test_review_queue.py -q
```

If a review action returns `Review item not found`, verify the `event_id` against the event snapshot. Do not identify events by title alone because titles can repeat.

## Rejected events have usable source links

Run the detail-page recovery tool. It leaves recovered events pending so they
can still be confirmed manually:

```powershell
python maintenance/recover_rejected_events.py --dry-run --limit 25
python maintenance/recover_rejected_events.py --limit 25
```

## Events are missing or duplicated

Check the venue-specific counts from `GET /venues`. Then inspect:

1. URL resolution and pagination.
2. Venue plugin selectors.
3. Date and time normalization.
4. The generated `event_id` inputs: normalized title, date, time, and link.
5. Deduplication counters in the coverage report.

Add a regression fixture under `tests/` before changing a parser rule.

## One venue fails

This usually indicates a changed venue page, blocked request, expired URL, or plugin selector mismatch. Capture the source URL, response status, a minimal HTML fixture, and the expected event fields. Test the venue in isolation before changing generic extraction logic.

## Playwright or browser failures

Confirm the dependency and browser installation:

```powershell
python maintenance/install_dependencies.py --mode all
python -m playwright install chromium
```

The scraper should fall back where possible. A browser failure is not automatically a data failure; check whether the venue has a usable non-browser response.


## Tests fail during collection

Install dependencies into the Python environment running pytest:

```powershell
python maintenance/install_dependencies.py --mode all
python -m pytest -q
```

When debugging a code change, run the narrowest relevant test first, then the full suite.

## What to capture in a bug report

- Date and time, including timezone
- Command or endpoint used
- Relevant `event_id` or venue name
- `OUTPUT_DIR` value, without secrets
- `/health` response
- Relevant log lines
- Coverage and event counts
- Whether the issue reproduces with a temporary output directory
- The code version or commit

Never include `API_KEY`, credentials, private URLs, or unredacted environment dumps.

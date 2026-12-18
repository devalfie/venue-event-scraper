# Maintenance Runbook

This is the first document to use when fixing or operating the scraper. The authoritative event store is `OUTPUT_DIR/venue_events.db`; the review interface is served from `OUTPUT_DIR/htmlview/`.

## Before changing code

1. Read [EVENT_FLOW.md](EVENT_FLOW.md) to identify the stage that owns the behavior.
2. Check the current database and latest scrape status.
3. Make a backup of the output directory before changing persistence or review logic.
4. Reproduce the issue with a focused test or a small temporary output directory.

Useful local commands:

```powershell
python -m pytest tests/test_review_queue.py -q
python -m pytest tests/test_data_quality.py -q
python -m py_compile api.py scrape_runner.py scraper/database.py scraper/review_queue.py scraper/venue_list.py
```

Run the complete suite with:

```powershell
python -m pytest -q
```

Install project dependencies first if test collection reports a missing module:

```powershell
python maintenance/install_dependencies.py --mode all
```

Use the maintenance installer when only one part of the project is needed:

```powershell
python maintenance/install_dependencies.py --mode all
python maintenance/install_dependencies.py --mode scraper
python maintenance/install_dependencies.py --mode api
```

The default mode is controlled by `INSTALL_MODE` at the top of
`maintenance/install_dependencies.py`. Add `--dry-run` to inspect the selected
packages without installing them. The package list is defined in that script;
there is no separate requirements file.

## Normal operating checks

Run a one-off scrape locally:

```powershell
python scrape_runner.py
```

Run the API locally:

```powershell
python api.py
```

Run only the local SQLite review view without the FastAPI service:

```powershell
python maintenance/local_viewer.py
```

Open `http://127.0.0.1:8765/`. The local viewer reads `data/venue_events.db`
directly through its small standard-library server and supports confirming or
rejecting pending events. Stop it with `Ctrl+C`.

Recover rejected events from their detail pages:

```powershell
python maintenance/recover_rejected_events.py --dry-run
python maintenance/recover_rejected_events.py
```

The recovery command examines rejected rows and incomplete pending rows with
event-specific links. It fetches each detail page, fills missing date/time/image
fields, and moves a successful recovery back to `pending` for human
confirmation. Use `--limit` to process a small batch first.

Recalculate deterministic confidence for existing database rows:

```powershell
python maintenance/recalculate_confidence.py --dry-run
python maintenance/recalculate_confidence.py
```

Run the dry-run first. The applied command updates evidence reasons and review
status in SQLite without using an LLM or requiring user input.

Check the API health response:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health
```

Check `status`, `last_run_success`, `last_scraped`, `event_count`, `fetch_errors`, and `status_text`. A failed or partial run is intentionally reported as degraded.

## Docker operations

```powershell
docker compose build
docker compose up -d
docker compose ps
docker compose logs --tail 200 scraper
docker compose logs --tail 200 api
docker compose run --rm scraper
```

The scraper and API must share the `venue_data` volume. If they use different volumes or `OUTPUT_DIR` values, the API will not see the scraper database.

## Change guide

| Change | Primary files | Minimum verification |
| --- | --- | --- |
| Add or repair venue parsing | `scraper/venue_list.py`, `scraper/plugins.py`, venue plugins | Relevant scraper regression test plus a temporary scrape fixture |
| Change confidence/review rules | `scraper/venue_list.py`, `scraper/review_queue.py`, `config.py` | Review queue tests and a payload test for each threshold branch |
| Change persistence/schema | `scraper/database.py`, `scraper/venue_list.py` | Review queue, data quality, migration, and compile checks |
| Change API filtering or output | `api.py` | API status tests and endpoint tests with a temporary `OUTPUT_DIR` |
| Change scheduling or failure handling | `scrape_runner.py` | `tests/test_scrape_runner.py` and a simulated exception |
| Change deployment | `Dockerfile`, `docker-compose.yml`, `DOCKER.md` | Build the image and run health checks |

## Data safety rules

- Do not delete `venue_events.db` before making a backup.
- Do not edit the SQLite file with a text editor.
- Treat `venue_events.db` as the only source of event truth; `data/htmlview/` contains presentation files only.
- Preserve `event_id` values when correcting events; review history and API callers depend on them.
- Keep generated output changes separate from parser changes when reviewing a pull request.

## Release checklist

- [ ] Focused tests pass.
- [ ] Full test suite passes, or the missing dependency/failure is recorded.
- [ ] `python -m py_compile` passes for changed Python files.
- [ ] Database schema changes include migration or compatibility behavior.
- [ ] Docker image builds successfully when deployment files changed.
- [ ] `/health` reports a healthy result after a manual scrape.
- [ ] Backup and rollback steps are known before production deployment.

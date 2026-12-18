# Tests

The test suite is organized by the behavior it protects.

## Test groups

| File | Coverage |
| --- | --- |
| `test_cli.py` | Command-line parsing, dependency initialization, and dry-run behavior |
| `test_config.py` | Environment settings, validation, and logging configuration |
| `test_data_quality.py` | Date handling, event payloads, persistence, and async fetch cleanup |
| `test_plugin_venues.py` | Venue-specific plugin selection and extraction |
| `test_review_queue.py` | SQLite-backed review queue actions and legacy compatibility |
| `test_scraper_fixes.py` | Known extraction, title filtering, date, and URL fixes |
| `test_scraper_regressions.py` | Previously fixed scraper regressions and fallback behavior |
| `test_scrape_runner.py` | Scheduled runner success and failure handling |
| `test_status_reporting.py` | API health, event filtering, pagination, metadata, and output status |

## Running tests

Run the full suite from the repository root:

```powershell
python -m pytest -q
```

Run the smallest useful test group while working:

```powershell
python -m pytest tests/test_review_queue.py -q
python -m pytest tests/test_scraper_fixes.py tests/test_scraper_regressions.py -q
python -m pytest tests/test_status_reporting.py -q
```

Run a single test by name:

```powershell
python -m pytest tests/test_review_queue.py -k approve -q
```

Compile the changed application modules separately from pytest:

```powershell
python -m py_compile api.py main.py scrape_runner.py config.py venue_config.py scraper/*.py
```

## Test isolation

Tests should use `tmp_path` for generated databases and output files. Do not point tests at the repository `data/` directory unless the test is explicitly read-only.

When adding a regression test:

1. Reproduce the behavior with the smallest fixture possible.
2. Assert the externally important result, not implementation details.
3. Use a descriptive test name explaining the failure it protects against.
4. Run the focused test first, then the full suite.

If collection fails because a dependency is missing, install the project requirements into the Python environment running pytest:

```powershell
python maintenance/install_dependencies.py --mode all
```

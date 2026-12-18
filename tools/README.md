# Tools

These scripts are maintenance and analysis helpers. They are not part of the scraper runtime.

## `analyze_data.py`

This read-only analysis script reads the current SQLite event snapshot, which is the authoritative store.

Reads generated files from `data/` and prints a quality summary, including:

- event counts and review status counts
- per-venue event and review-status counts
- upcoming and past dates relative to the current date
- missing or invalid dates, missing times/links, and likely duplicate rows
- latest scrape diagnostics when they are present in run metadata

Run it from the repository root:

```powershell
python tools/analyze_data.py
```

It does not require generated CSV/JSON exports and does not write files. Use `--output-dir` to analyze another database directory.

## `fix_junk_phrases.py`

Performs a targeted source edit against `scraper/venue_list.py`. Because it rewrites source code directly, treat it as a one-off repair script rather than a normal read-only analysis tool.

Before running it:

1. Create a Git commit or copy the affected file.
2. Review the regular expression and replacement.
3. Run it from the repository root.
4. Inspect the diff immediately.
5. Run the scraper regression tests and compile checks.

```powershell
Copy-Item scraper\venue_list.py scraper\venue_list.py.bak
python tools/fix_junk_phrases.py
git diff -- scraper/venue_list.py
python -m pytest tests/test_scraper_fixes.py tests/test_scraper_regressions.py -q
python -m py_compile scraper/venue_list.py
```

Restore the backup only after confirming it is the correct pre-change version:

```powershell
Copy-Item scraper\venue_list.py.bak scraper\venue_list.py
Remove-Item scraper\venue_list.py.bak
```

## General rules

- Run tools from the repository root so relative paths resolve correctly.
- Work on a copy of `data/` when experimenting with generated outputs.
- Never run repair scripts against production data without a backup.
- Prefer adding a regression test for a discovered issue before making a permanent parser change.
- Keep generated reports and temporary backups out of source control.

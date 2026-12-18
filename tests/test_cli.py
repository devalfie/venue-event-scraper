import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main
from main import build_parser, parse_args


def test_parse_args_supports_cli_overrides(monkeypatch):
    monkeypatch.setenv("SCRAPER_CONCURRENCY", "4")
    parser = build_parser()
    args = parser.parse_args(["--venue", "Example", "--timeout", "15", "--concurrency", "6", "--dry-run"])
    assert args.venue == "Example"
    assert args.timeout == 15
    assert args.concurrency == 6
    assert args.dry_run is True


def test_parse_args_uses_environment_defaults(monkeypatch):
    monkeypatch.setenv("SCRAPER_CONCURRENCY", "8")
    args = parse_args([])
    assert args.concurrency == 8


def test_run_initializes_runtime_before_loading_scraper(monkeypatch):
    called = []

    def load_scraper_functions():
        called.append("scraper_import")
        return lambda **kwargs: [], lambda events, output_dir: {}

    monkeypatch.setattr(main, "_RUNTIME_INITIALIZED", False)
    monkeypatch.setattr(main, "ensure_dependencies", lambda: called.append("deps"))
    monkeypatch.setattr(main, "ensure_playwright_browser", lambda: called.append("browser"))
    monkeypatch.setattr(main, "_load_scraper_functions", load_scraper_functions)

    main.run(main.parse_args(["--dry-run"]))

    assert called == ["deps", "browser", "scraper_import"]

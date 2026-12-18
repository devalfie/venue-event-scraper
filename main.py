import argparse
"""Command-line entry point for the venue scraper."""

import argparse
import importlib.util
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from config import LOGGER, SETTINGS

def ensure_dependencies() -> None:
    required_modules = ["requests", "bs4", "playwright", "aiohttp"]
    missing = [name for name in required_modules if importlib.util.find_spec(name) is None]

    if not missing:
        return

    project_dir = Path(__file__).resolve().parent
    installer = project_dir / "maintenance" / "install_dependencies.py"
    if not installer.exists():
        raise RuntimeError(f"Dependency installer not found: {installer}")

    LOGGER.info("Installing missing scraper dependencies using %s...", installer.name)
    subprocess.check_call([sys.executable, str(installer), "--mode", "scraper"])

    missing_after_install = [name for name in required_modules if importlib.util.find_spec(name) is None]
    if missing_after_install:
        raise RuntimeError(f"Missing dependencies after installation: {', '.join(missing_after_install)}")


def ensure_playwright_browser() -> None:
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:
        print(f"Playwright is unavailable, browser fallback disabled: {exc}")
        return

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            browser.close()
    except Exception:
        LOGGER.warning("Installing Playwright Chromium browser...")
        try:
            subprocess.check_call([sys.executable, "-m", "playwright", "install", "chromium"])
        except Exception as install_exc:
            LOGGER.exception("Unable to install Playwright Chromium automatically: %s", install_exc)


_RUNTIME_INITIALIZED = False


def initialize_runtime_environment() -> None:
    global _RUNTIME_INITIALIZED
    if _RUNTIME_INITIALIZED:
        return
    ensure_dependencies()
    ensure_playwright_browser()
    _RUNTIME_INITIALIZED = True


def _load_scraper_functions() -> tuple[Callable[..., Any], Callable[..., Any]]:
    from venue_list import get_venue_event_data, save_venue_event_data

    return get_venue_event_data, save_venue_event_data


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run the venue scraper")
    parser.add_argument("--venue", help="Optional venue name filter")
    parser.add_argument("--timeout", type=int, default=20, help="Request timeout per page in seconds")
    parser.add_argument(
        "--concurrency",
        type=int,
        default=SETTINGS.scraper_concurrency,
        help="Concurrency for venue scraping",
    )
    parser.add_argument("--dry-run", action="store_true", help="Generate output only for a dry run without writing files")
    return parser


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.concurrency is None:
        args.concurrency = SETTINGS.scraper_concurrency
    if args.timeout is None:
        args.timeout = 20
    return args


def run(args: argparse.Namespace | None = None) -> dict[str, object]:
    initialize_runtime_environment()
    get_venue_event_data, save_venue_event_data = _load_scraper_functions()
    parsed_args = args or parse_args()
    if parsed_args.timeout <= 0:
        raise ValueError("timeout must be a positive integer")
    if parsed_args.concurrency <= 0:
        raise ValueError("concurrency must be a positive integer")

    output_dir = SETTINGS.output_dir
    LOGGER.info("Starting venue scraper")
    if parsed_args.venue:
        LOGGER.info("Venue filter enabled: %s", parsed_args.venue)
    events = get_venue_event_data(
        concurrency=parsed_args.concurrency,
        timeout=parsed_args.timeout,
        venue_name_filter=parsed_args.venue,
    )
    LOGGER.info("Scrape returned %s events", len(events))
    if parsed_args.dry_run:
        LOGGER.info("Dry run: skipping file write")
        return {"events": len(events), "output_dir": str(output_dir), "dry_run": True}

    paths = save_venue_event_data(events, output_dir=output_dir)
    LOGGER.info("Saved calendar output:")
    for name, path in paths.items():
        LOGGER.info("- %s: %s", name, path)
    return {"events": len(events), "paths": paths, "output_dir": str(output_dir), "dry_run": False}


if __name__ == "__main__":
    run(parse_args())
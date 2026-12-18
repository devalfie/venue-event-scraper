"""Scheduled scraper entry point used by the Docker scraper service."""

from __future__ import annotations

import argparse
import time

from config import LOGGER, SETTINGS
from venue_list import get_venue_event_data, save_event_data, save_venue_event_data


def run_once() -> dict[str, object]:
    """Run one scrape and persist outputs, recording failures as failed runs."""
    try:
        events = get_venue_event_data(concurrency=SETTINGS.scraper_concurrency)
        paths = save_venue_event_data(events, output_dir=SETTINGS.output_dir)
        return {"events": len(events), "paths": paths, "status": "completed"}
    except Exception as exc:
        LOGGER.exception("Scheduled scrape failed: %s", exc)
        try:
            save_event_data(
                [],
                output_dir=SETTINGS.output_dir,
                last_run_success=False,
                status="failed",
            )
        except Exception:
            LOGGER.exception("Unable to persist failed scrape metadata")
        return {"events": 0, "status": "failed", "error": str(exc)}


def run_forever(interval_hours: float | None = None) -> None:
    """Run continuously, surviving individual scrape failures."""
    interval_seconds = (interval_hours or SETTINGS.scrape_interval_hours) * 3600
    while True:
        run_once()
        try:
            time.sleep(interval_seconds)
        except KeyboardInterrupt:
            LOGGER.info("Scheduled scraper stopped")
            return


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run the venue scraper once or on a schedule")
    parser.add_argument(
        "--loop",
        action="store_true",
        help="Keep running on the configured schedule instead of exiting after one scrape",
    )
    args = parser.parse_args()
    if args.loop:
        run_forever()
    else:
        run_once()
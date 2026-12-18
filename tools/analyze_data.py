"""Analyze the current SQLite event snapshot for coverage and quality."""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import date
from pathlib import Path
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scraper.database import get_events, get_latest_scrape_run


def summarize_events(events: list[dict[str, Any]], today: date | None = None) -> dict[str, Any]:
    reference_date = today or date.today()
    review_statuses: Counter[str] = Counter()
    years: Counter[str] = Counter()
    venues: dict[str, Counter[str]] = {}
    seen_events: set[tuple[str, str, str, str]] = set()
    missing_dates = 0
    invalid_dates = 0
    past_events = 0
    upcoming_events = 0
    events_with_time = 0
    events_with_link = 0
    calendar_eligible = 0
    duplicate_rows = 0

    for event in events:
        venue = str(event.get("venue") or "Unknown venue").strip()
        venue_summary = venues.setdefault(venue, Counter())
        venue_summary["event_count"] += 1

        status = event.get("review_status")
        status_key = str(status or "unset")
        review_statuses[status_key] += 1
        venue_summary[status_key] += 1

        title = str(event.get("title") or "").strip()
        date_text = str(event.get("date") or "").strip()
        time_text = str(event.get("time") or "").strip()
        link = str(event.get("link") or "").strip()

        if not date_text:
            missing_dates += 1
            venue_summary["missing_date"] += 1
        else:
            try:
                event_date = date.fromisoformat(date_text)
            except ValueError:
                invalid_dates += 1
                venue_summary["invalid_date"] += 1
            else:
                years[str(event_date.year)] += 1
                if event_date < reference_date:
                    past_events += 1
                else:
                    upcoming_events += 1
                if status in ("approved", None):
                    calendar_eligible += 1

        if time_text:
            events_with_time += 1
        else:
            venue_summary["missing_time"] += 1
        if link:
            events_with_link += 1
        else:
            venue_summary["missing_link"] += 1

        normalized_title = " ".join(title.casefold().split())
        duplicate_key = (venue.casefold(), normalized_title, date_text, time_text)
        if normalized_title and date_text and duplicate_key in seen_events:
            duplicate_rows += 1
        seen_events.add(duplicate_key)

    venue_rows = [
        {"venue": venue, **dict(counts)}
        for venue, counts in sorted(venues.items(), key=lambda item: item[0].casefold())
    ]
    return {
        "total_events": len(events),
        "review_statuses": dict(review_statuses),
        "unique_venues": len(venues),
        "missing_dates": missing_dates,
        "invalid_dates": invalid_dates,
        "past_events": past_events,
        "upcoming_events": upcoming_events,
        "events_with_time": events_with_time,
        "events_with_link": events_with_link,
        "calendar_eligible": calendar_eligible,
        "years": dict(sorted(years.items())),
        "duplicate_rows": duplicate_rows,
        "venues": venue_rows,
    }


def print_report(summary: dict[str, Any], latest_run: dict[str, Any]) -> None:
    statuses = summary["review_statuses"]
    total = summary["total_events"]
    print("=== EVENT SUMMARY ===")
    print(f"Stored events: {total}")
    print(f"Approved: {statuses.get('approved', 0)}")
    print(f"Pending: {statuses.get('pending', 0)}")
    print(f"Rejected: {statuses.get('rejected', 0)}")
    print(f"Calendar eligible (approved or unset, valid date): {summary['calendar_eligible']}")
    print(f"Unique venues: {summary['unique_venues']}")
    print(f"Upcoming dated events: {summary['upcoming_events']}")
    print(f"Past dated events: {summary['past_events']}")
    print(f"Missing dates: {summary['missing_dates']}; invalid dates: {summary['invalid_dates']}")
    print(f"Missing times: {total - summary['events_with_time']}; missing links: {total - summary['events_with_link']}")
    print(f"Duplicate event rows by venue/title/date/time: {summary['duplicate_rows']}")
    print(f"Date distribution: {summary['years']}")

    if latest_run:
        print("\n=== LATEST SCRAPE ===")
        print(
            f"Status: {latest_run.get('status', 'unknown')}; "
            f"venues: {latest_run.get('venues_succeeded', 0)}/{latest_run.get('venues_attempted', 0)}; "
            f"fetch errors: {latest_run.get('fetch_errors', 0)}"
        )
        diagnostics = latest_run.get("venue_diagnostics") or {}
        if diagnostics:
            print("Venue  Events  Fetch errors  Candidates  Rejected  Deduped")
            for venue, values in sorted(diagnostics.items(), key=lambda item: item[0].casefold()):
                print(
                    f"{venue}  {values.get('event_count', 0)}  {values.get('fetch_errors', 0)}  "
                    f"{values.get('candidates_attempted', 0)}  {values.get('rejected', 0)}  {values.get('deduped', 0)}"
                )
        else:
            print("Per-venue scrape diagnostics are not recorded for this run.")

    print("\n=== VENUE EVENT COUNTS ===")
    for venue in summary["venues"]:
        print(
            f"{venue['venue']}: {venue['event_count']} events "
            f"({venue.get('approved', 0)} approved, {venue.get('pending', 0)} pending, "
            f"{venue.get('rejected', 0)} rejected)"
        )


def main(argv: list[str] | None = None) -> int:
    default_data_dir = ROOT / "data"
    parser = argparse.ArgumentParser(description="Analyze stored venue event coverage and quality")
    parser.add_argument("--output-dir", type=Path, default=default_data_dir, help="Directory containing venue_events.db")
    args = parser.parse_args(argv)

    events = get_events(args.output_dir)
    latest_run = get_latest_scrape_run(args.output_dir)
    print_report(summarize_events(events), latest_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
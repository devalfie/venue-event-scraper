"""Recalculate deterministic confidence for existing SQLite events."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scraper.confidence import apply_confidence
from scraper.database import get_events, update_event
from scraper.venue_list import _is_event_link


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Recalculate event confidence from stored evidence")
    parser.add_argument("--dry-run", action="store_true", help="Report changes without updating SQLite")
    parser.add_argument("--limit", type=int, help="Maximum events to process")
    args = parser.parse_args(argv)

    events = get_events(ROOT / "data")
    if args.limit is not None:
        events = events[:args.limit]

    counts = {"examined": 0, "approved": 0, "pending": 0, "rejected": 0}
    for event in events:
        reasons = set(event.get("confidence_reasons") or [])
        if _is_event_link(str(event.get("link") or "")):
            reasons.add("event_specific_link")
        if event.get("date"):
            reasons.add("valid_date")
        if event.get("time"):
            reasons.add("valid_time")
        if event.get("detail_page_fetched"):
            reasons.add("detail_page_fetched")
        event["confidence_reasons"] = sorted(reasons)
        result = apply_confidence(event)
        counts["examined"] += 1
        counts[result["review_status"]] = counts.get(result["review_status"], 0) + 1
        if not args.dry_run:
            update_event(event, ROOT / "data")

    print(json.dumps(counts, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

from __future__ import annotations

from pathlib import Path
from typing import Any

import requests

from .database import get_events, update_event
from .database import get_cached_page, save_cached_page
from .venue_list import _is_event_link, _normalize_title, extract_event_details_from_html, fetch_page

RECOVERY_PARSER_VERSION = "recovery-1"


def recover_rejected_events(
    output_dir: str | Path | None = None,
    *,
    timeout: int = 20,
    limit: int | None = None,
    dry_run: bool = False,
) -> dict[str, int]:
    """Recover rejected events by reading their event detail pages.

    Recovered rows are moved back to ``pending`` rather than approved, so a
    human can confirm the enriched data in the review view.
    """
    events = [
        event for event in get_events(output_dir)
        if event.get("review_status") == "rejected"
        or (
            event.get("review_status") == "pending"
            and (not event.get("date") or not event.get("time"))
        )
    ]
    candidates = [
        event for event in events
        if _is_event_link(str(event.get("link") or ""))
    ]
    if limit is not None:
        candidates = candidates[:limit]

    stats = {
        "candidates_examined": len(candidates),
        "detail_pages_fetched": 0,
        "events_recovered": 0,
        "events_unchanged": 0,
        "fetch_errors": 0,
        "cache_hits": 0,
        "cache_writes": 0,
    }
    session = requests.Session()

    for event in candidates:
        link = str(event.get("link") or "")
        try:
            cached = get_cached_page(link, output_dir, parser_version=RECOVERY_PARSER_VERSION)
            if cached:
                html = str(cached["html"])
                stats["cache_hits"] += 1
            else:
                html = fetch_page(link, timeout=timeout, session=session, venue_name=str(event.get("venue") or ""))
                save_cached_page(link, html, output_dir, parser_version=RECOVERY_PARSER_VERSION)
                stats["cache_writes"] += 1
            stats["detail_pages_fetched"] += 1
            detail_events = extract_event_details_from_html(
                html,
                str(event.get("venue") or ""),
                link,
                diagnostics={
                    "html_candidates": 0,
                    "structured_candidates": 0,
                    "rejected": 0,
                    "deduped": 0,
                    "fetch_errors": 0,
                },
            )
            matching = _matching_detail_event(event, detail_events)
            if matching is None:
                stats["events_unchanged"] += 1
                continue

            changed = False
            for field in ("date", "time", "image_url"):
                value = matching.get(field)
                if value and not event.get(field):
                    event[field] = value
                    changed = True

            if changed:
                event["enrichment_attempts"] = int(event.get("enrichment_attempts", 0)) + 1
                event["recovery_status"] = "recovered"
                event["review_status"] = "pending"
                event["recovery_method"] = "event_detail_page"
                stats["events_recovered"] += 1
                if not dry_run:
                    update_event(event, output_dir)
            else:
                stats["events_unchanged"] += 1
        except Exception:
            stats["fetch_errors"] += 1

    return stats


def _matching_detail_event(
    original: dict[str, Any],
    detail_events: list[dict[str, Any]],
) -> dict[str, Any] | None:
    if not detail_events:
        return None
    original_title = _normalize_title(str(original.get("title") or ""))
    for event in detail_events:
        if _normalize_title(str(event.get("title") or "")) == original_title:
            return event
    return detail_events[0]

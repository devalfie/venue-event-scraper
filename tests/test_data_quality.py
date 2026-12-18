import json
import sqlite3
from datetime import date
from pathlib import Path
import sys
from unittest.mock import patch
import asyncio

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scraper import venue_list
from tools.analyze_data import summarize_events


def test_format_date_supports_numeric_day_first_dates():
    assert venue_list._format_date("15/07/2026") == "2026-07-15"
    assert venue_list._format_date("15-07-2026") == "2026-07-15"


def test_format_date_rolls_yearless_dates_forward():
    with patch.object(venue_list, "date") as mocked_date:
        mocked_date.today.return_value = date(2026, 11, 1)
        assert venue_list._format_date("15 January") == "2027-01-15"


def test_postprocess_preserves_same_day_different_times():
    events = [
        {"title": "Example Show", "date": "2026-08-01", "time": "14:00", "link": "https://example.com/matinee"},
        {"title": "Example Show", "date": "2026-08-01", "time": "19:00", "link": "https://example.com/evening"},
    ]

    processed = venue_list._postprocess_events(events, "Example Venue", "https://example.com")

    assert len(processed) == 2
    assert {event["time"] for event in processed} == {"14:00", "19:00"}


def test_postprocess_generates_id_when_link_is_missing():
    processed = venue_list._postprocess_events(
        [{"title": "Example Show", "date": "2026-08-01", "time": "19:00"}],
        "Example Venue",
        "https://example.com",
    )

    assert processed[0]["event_id"]


def test_calendar_payload_applies_low_confidence_review_boost(tmp_path):
    events = [
        {
            "title": "Example Show",
            "date": "2026-08-01",
            "time": "19:00",
            "link": "https://example.com/events/example-show",
            "venue": "Example Venue",
            "confidence_score": 20,
        }
    ]

    payload = venue_list.build_calendar_payload(events, output_dir=tmp_path)

    assert payload[0]["confidence_score"] == 0.35
    assert payload[0]["score"] == 0.35


def test_save_event_data_persists_failed_run_metadata(tmp_path):
    venue_list.save_event_data(
        [],
        output_dir=tmp_path,
        duration_seconds=2.5,
        last_run_success=False,
        status="failed",
    )

    connection = sqlite3.connect(tmp_path / "venue_events.db")
    metadata = connection.execute("SELECT run_json FROM scrape_runs ORDER BY created_at DESC LIMIT 1").fetchone()[0]

    assert '"duration_seconds": 2.5' in metadata
    assert '"last_run_success": false' in metadata
    assert '"status": "failed"' in metadata


def test_save_event_data_persists_per_venue_diagnostics(tmp_path):
    diagnostics = {
        "Example Venue": {
            "event_count": 2,
            "candidates_attempted": 3,
            "rejected": 1,
            "deduped": 0,
            "fetch_errors": 0,
        }
    }
    summary = {
        "duration_seconds": 1.0,
        "venues_attempted": 1,
        "venues_succeeded": 1,
        "fetch_errors": 0,
        "venue_diagnostics": diagnostics,
        "updated_at": None,
    }

    with patch.object(venue_list, "_LAST_SCRAPE_SUMMARY", summary):
        venue_list.save_event_data([], output_dir=tmp_path)

    metadata = json.loads(
        sqlite3.connect(tmp_path / "venue_events.db")
        .execute("SELECT run_json FROM scrape_runs ORDER BY created_at DESC LIMIT 1")
        .fetchone()[0]
    )
    assert metadata["venue_diagnostics"] == diagnostics


def test_save_event_data_assigns_unique_ids_for_colliding_events(tmp_path):
    events = [
        {"venue": "Venue A", "title": "Shared Event", "date": "2026-08-01", "time": "19:00", "link": "https://example.com/event", "source_url": "https://example.com/a"},
        {"venue": "Venue B", "title": "Shared Event", "date": "2026-08-01", "time": "19:00", "link": "https://example.com/event", "source_url": "https://example.com/b"},
        {"venue": "Venue C", "title": "Shared Event", "date": "2026-08-01", "time": "19:00", "link": "https://example.com/event", "source_url": "https://example.com/c", "event_id": "same-id"},
        {"venue": "Venue D", "title": "Shared Event", "date": "2026-08-01", "time": "19:00", "link": "https://example.com/event", "source_url": "https://example.com/d", "event_id": "same-id"},
    ]

    venue_list.save_event_data(events, output_dir=tmp_path)

    stored_events = [json.loads(row[0]) for row in sqlite3.connect(tmp_path / "venue_events.db").execute("SELECT event_json FROM events")]
    assert len(stored_events) == 4
    assert len({event["event_id"] for event in stored_events}) == 4


def test_async_fetch_page_closes_owned_session():
    class ResponseContext:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return False

        async def text(self):
            return "<html></html>"

    class Session:
        def __init__(self):
            self.closed = False

        def get(self, *args, **kwargs):
            return ResponseContext()

        async def close(self):
            self.closed = True

    session = Session()

    with patch.object(venue_list.aiohttp, "ClientSession", return_value=session):
        result = asyncio.run(venue_list.async_fetch_page("https://example.com", timeout=1))

    assert result == "<html></html>"
    assert session.closed is True


def test_async_scrape_all_venues_rejects_invalid_limits():
    for keyword, value in (("timeout", 0), ("concurrency", 0)):
        kwargs = {keyword: value}
        try:
            asyncio.run(venue_list.async_scrape_all_venues("missing.csv", **kwargs))
        except ValueError as exc:
            assert keyword in str(exc)
        else:
            raise AssertionError(f"Invalid {keyword} was accepted")


def test_analyze_data_uses_reference_date_and_separates_calendar_eligibility():
    events = [
        {"venue": "Example", "title": "Past Show", "date": "2026-05-01", "review_status": "approved"},
        {"venue": "Example", "title": "Future Show", "date": "2026-12-01", "review_status": "pending"},
        {"venue": "Other", "title": "Undated Candidate", "date": "", "link": "https://example.com/events/candidate", "review_status": "pending"},
    ]

    summary = summarize_events(events, today=date(2026, 9, 29))

    assert summary["total_events"] == 3
    assert summary["upcoming_events"] == 1
    assert summary["past_events"] == 1
    assert summary["missing_dates"] == 1
    assert summary["calendar_eligible"] == 1
    assert summary["unique_venues"] == 2


def test_analyze_data_handles_empty_snapshot():
    summary = summarize_events([], today=date(2026, 9, 29))

    assert summary["total_events"] == 0
    assert summary["unique_venues"] == 0
    assert summary["upcoming_events"] == 0

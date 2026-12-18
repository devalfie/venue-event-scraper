import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient

import api
from scraper import venue_list
from scraper.database import get_event_counts_by_venue, get_events, get_latest_scrape_run


def test_save_event_data_writes_status_metadata(tmp_path):
    paths = venue_list.save_event_data(
        [
            {
                "venue": "Example Venue",
                "title": "Example Event",
                "date": "2026-08-01",
                "time": "19:00",
                "link": "https://example.com/event",
                "image_url": "",
                "source_url": "https://example.com",
            }
        ],
        output_dir=tmp_path,
    )

    metadata = get_latest_scrape_run(tmp_path)
    assert metadata["last_run_success"] is True
    assert metadata["event_count"] == 1
    assert metadata["venue_count"] == 1
    assert metadata["status"] == "completed"
    assert paths["database_path"] == str(tmp_path / "venue_events.db")


def test_save_event_data_writes_csv_for_full_payload(tmp_path):
    events = [
        {
            "event_id": "abc123",
            "venue": "Example Venue",
            "title": "Example Event",
            "date": "2026-08-01",
            "time": "19:00",
            "link": "https://example.com/event",
            "image_url": "",
            "source_url": "https://example.com",
            "confidence_score": 45.0,
            "review_status": "pending",
            "reviewer": None,
            "reviewed_at": None,
            "review_notes": None,
            "original_data": {"title": "Example Event"},
            "final_data": {"title": "Example Event"},
            "change_log": [],
        }
    ]

    paths = venue_list.save_event_data(events, output_dir=tmp_path)
    stored_events = get_events(tmp_path)
    assert stored_events[0]["event_id"] == "abc123"
    assert stored_events[0]["confidence_score"] == 45.0
    assert stored_events[0]["review_status"] == "pending"
    assert paths["database_path"] == str(tmp_path / "venue_events.db")


def test_health_reports_metadata_from_output_dir(tmp_path):
    venue_list.save_event_data(
        [{"event_id": "health-1", "venue": "Example", "title": "Example"}],
        output_dir=tmp_path,
        duration_seconds=2.5,
        last_run_success=True,
        status="completed",
    )

    original_output_dir = api.OUTPUT_DIR
    api.OUTPUT_DIR = tmp_path
    try:
        with TestClient(api.app) as client:
            response = client.get("/health")
    finally:
        api.OUTPUT_DIR = original_output_dir

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["event_count"] == 1
    assert payload["last_run_success"] is True


def test_health_handles_corrupt_metadata_json(tmp_path):
    original_output_dir = api.OUTPUT_DIR
    api.OUTPUT_DIR = tmp_path
    try:
        with TestClient(api.app) as client:
            response = client.get("/health")
    finally:
        api.OUTPUT_DIR = original_output_dir

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "degraded"
    assert payload["status_text"] == "unknown"
    assert payload["last_run_success"] is False


def test_health_reports_failed_run_as_degraded(tmp_path):
    venue_list.save_event_data(
        [],
        output_dir=tmp_path,
        duration_seconds=2.5,
        last_run_success=False,
        status="failed",
    )

    original_output_dir = api.OUTPUT_DIR
    api.OUTPUT_DIR = tmp_path
    try:
        with TestClient(api.app) as client:
            response = client.get("/health")
    finally:
        api.OUTPUT_DIR = original_output_dir

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "degraded"
    assert payload["last_run_success"] is False
    assert payload["fetch_errors"] == 0


def test_health_exposes_partial_run_with_available_events(tmp_path):
    venue_list.save_event_data(
        [{"event_id": "partial-1", "venue": "Example", "title": "Example"}],
        output_dir=tmp_path,
        last_run_success=True,
        status="partial",
    )

    original_output_dir = api.OUTPUT_DIR
    api.OUTPUT_DIR = tmp_path
    try:
        with TestClient(api.app) as client:
            response = client.get("/health")
    finally:
        api.OUTPUT_DIR = original_output_dir

    assert response.json()["status"] == "degraded"
    assert response.json()["data_available"] is True
    assert response.json()["status_text"] == "partial"


def test_events_endpoint_rejects_invalid_dates(tmp_path):
    original_output_dir = api.OUTPUT_DIR
    api.OUTPUT_DIR = tmp_path
    try:
        with TestClient(api.app) as client:
            response = client.get("/events", params={"date_from": "not-a-date"}, headers={"X-API-Key": "changeme"})
    finally:
        api.OUTPUT_DIR = original_output_dir

    assert response.status_code == 400
    assert "Invalid date" in response.json()["detail"]


def test_events_endpoint_rejects_inverted_date_range(tmp_path):
    original_output_dir = api.OUTPUT_DIR
    api.OUTPUT_DIR = tmp_path
    try:
        with TestClient(api.app) as client:
            response = client.get(
                "/events",
                params={"date_from": "2026-08-02", "date_to": "2026-08-01"},
                headers={"X-API-Key": "changeme"},
            )
    finally:
        api.OUTPUT_DIR = original_output_dir

    assert response.status_code == 400
    assert "date_from" in response.json()["detail"]


def test_events_endpoint_returns_pagination_headers(tmp_path):
    events = [
        {"venue": "Venue A", "title": "Event One", "date": "2026-08-01", "time": "19:00", "link": "https://example.com/1", "image_url": "", "source_url": "https://example.com"},
        {"venue": "Venue B", "title": "Event Two", "date": "2026-08-02", "time": "19:00", "link": "https://example.com/2", "image_url": "", "source_url": "https://example.com"},
    ]
    venue_list.save_event_data(events, output_dir=tmp_path)

    original_output_dir = api.OUTPUT_DIR
    api.OUTPUT_DIR = tmp_path
    try:
        with TestClient(api.app) as client:
            response = client.get("/events", params={"limit": 1, "offset": 1}, headers={"X-API-Key": "changeme"})
    finally:
        api.OUTPUT_DIR = original_output_dir

    assert response.status_code == 200
    assert response.headers["X-Total-Count"] == "2"
    assert response.headers["X-Returned-Count"] == "1"
    assert response.headers["X-Offset"] == "1"
    assert response.headers["X-Limit"] == "1"


def test_save_event_data_replaces_events_in_database(tmp_path):
    venue_list.save_event_data([
        {"venue": "Venue A", "title": "Event One", "date": "2026-08-01", "time": "19:00", "link": "https://example.com/1", "image_url": "", "source_url": "https://example.com"}
    ], output_dir=tmp_path)

    assert len(get_events(tmp_path)) == 1
    assert get_latest_scrape_run(tmp_path)["status"] == "completed"


def test_event_counts_by_venue_uses_database_aggregate(tmp_path):
    venue_list.save_event_data(
        [
            {"venue": "Venue B", "title": "One"},
            {"venue": "Venue A", "title": "Two"},
            {"venue": "Venue A", "title": "Three"},
            {"venue": "", "title": "No venue"},
        ],
        output_dir=tmp_path,
    )

    assert get_event_counts_by_venue(tmp_path) == [
        {"venue": "Venue A", "event_count": 2},
        {"venue": "Venue B", "event_count": 1},
    ]

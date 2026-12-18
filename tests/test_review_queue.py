from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT))

from scraper.review_queue import apply_review_action, build_review_queue, load_review_queue


def test_build_review_queue_and_load(tmp_path):
    events = [
        {
            "event_id": "evt1",
            "title": "Example Event",
            "date": "2026-08-10",
            "time": "19:00",
            "link": "https://example.com/event",
            "source_url": "https://example.com",
            "confidence_score": 30.0,
            "review_status": "pending",
            "original_data": {},
            "final_data": {},
            "change_log": [],
        }
    ]
    queue = build_review_queue(events, output_dir=tmp_path)
    assert queue["item_count"] == 1
    loaded = load_review_queue(output_dir=tmp_path)
    assert loaded["item_count"] == 1
    assert loaded["review_items"][0]["event_id"] == "evt1"


def test_apply_review_action_approves_event(tmp_path):
    events = [
        {
            "event_id": "evt2",
            "title": "Example Event 2",
            "date": "2026-08-12",
            "time": "20:00",
            "link": "https://example.com/event2",
            "source_url": "https://example.com",
            "confidence_score": 35.0,
            "review_status": "pending",
            "original_data": {},
            "final_data": {},
            "change_log": [],
        }
    ]
    build_review_queue(events, output_dir=tmp_path)
    item = apply_review_action(
        event_id="evt2",
        action="approve",
        reviewer="tester",
        notes="Looks good",
        corrected_fields={"title": "Example Event 2 Updated"},
        output_dir=tmp_path,
    )
    assert item["review_status"] == "approved"
    assert item["reviewer"] == "tester"
    assert item["review_notes"] == "Looks good"
    assert item["final_data"]["title"] == "Example Event 2 Updated"
    assert item["change_log"][0]["field"] == "title"


def test_apply_review_action_rejects_event(tmp_path):
    events = [
        {
            "event_id": "evt3",
            "title": "Example Event 3",
            "date": "2026-08-14",
            "time": "18:00",
            "link": "https://example.com/event3",
            "source_url": "https://example.com",
            "confidence_score": 20.0,
            "review_status": "pending",
            "original_data": {},
            "final_data": {},
            "change_log": [],
        }
    ]
    build_review_queue(events, output_dir=tmp_path)
    item = apply_review_action(
        event_id="evt3",
        action="reject",
        reviewer="tester",
        notes="Not a valid event",
        output_dir=tmp_path,
    )
    assert item["review_status"] == "rejected"
    assert item["reviewer"] == "tester"
    assert item["review_notes"] == "Not a valid event"
    assert item["change_log"] == []


def test_load_review_queue_handles_corrupt_json(tmp_path):
    queue_path = tmp_path / "review_queue.json"
    queue_path.write_text('{"review_items": [', encoding="utf-8")

    loaded = load_review_queue(output_dir=tmp_path)

    assert loaded == {"review_items": []}

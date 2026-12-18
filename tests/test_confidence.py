from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scraper.confidence import apply_confidence, score_event


def test_complete_detail_evidence_auto_approves():
    result = score_event(
        {
            "title": "Example Show",
            "date": "2026-09-20",
            "time": "19:30",
            "link": "https://example.com/events/example-show",
            "confidence_reasons": [
                "detail_page_fetched",
                "title_match",
                "valid_date",
                "valid_time",
                "event_specific_link",
                "structured_event_data",
                "venue_match",
            ],
        }
    )
    assert result.score == 1.0
    assert result.status == "approved"


def test_identified_incomplete_event_stays_pending():
    event = {
        "title": "Example Show",
        "link": "https://example.com/events/example-show",
        "confidence_reasons": ["event_specific_link", "venue_match"],
    }
    apply_confidence(event)
    assert event["review_status"] == "pending"
    assert "incomplete_but_identified" in event["confidence_reasons"]


def test_navigation_evidence_rejects_candidate():
    result = score_event(
        {
            "title": "Accessibility",
            "navigation_candidate": True,
            "link": "https://example.com/accessibility",
        }
    )
    assert result.status == "rejected"

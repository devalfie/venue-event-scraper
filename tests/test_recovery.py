import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scraper.database import get_cached_page, get_events, replace_events
from scraper.recovery import recover_rejected_events


def test_recover_rejected_event_from_detail_page(tmp_path):
    replace_events(
        [
            {
                "event_id": "event-1",
                "venue": "Example Venue",
                "title": "Example Show",
                "date": "",
                "time": "",
                "link": "https://example.com/events/example-show",
                "source_url": "https://example.com/events",
                "review_status": "rejected",
            }
        ],
        tmp_path,
    )

    with patch("scraper.recovery.fetch_page", return_value="<html>detail</html>"), patch(
        "scraper.recovery.extract_event_details_from_html",
        return_value=[
            {
                "title": "Example Show",
                "date": "2026-09-20",
                "time": "19:30",
                "image_url": "https://example.com/image.jpg",
            }
        ],
    ):
        stats = recover_rejected_events(tmp_path, timeout=5)

    assert stats["candidates_examined"] == 1
    assert stats["events_recovered"] == 1
    recovered = get_events(tmp_path)[0]
    assert recovered["review_status"] == "pending"
    assert recovered["date"] == "2026-09-20"
    assert recovered["time"] == "19:30"
    assert recovered["recovery_method"] == "event_detail_page"


def test_recovery_reuses_cached_detail_page(tmp_path):
    replace_events(
        [{
            "event_id": "event-2",
            "venue": "Example Venue",
            "title": "Cached Show",
            "date": "",
            "time": "",
            "link": "https://example.com/events/cached-show",
            "source_url": "https://example.com/events",
            "review_status": "rejected",
        }],
        tmp_path,
    )
    with patch("scraper.recovery.fetch_page", return_value="<html>cached</html>") as fetch_mock, patch(
        "scraper.recovery.extract_event_details_from_html", return_value=[]
    ):
        recover_rejected_events(tmp_path, timeout=5)
        recover_rejected_events(tmp_path, timeout=5)

    fetch_mock.assert_called_once()
    assert get_cached_page("https://example.com/events/cached-show", tmp_path, parser_version="recovery-1")
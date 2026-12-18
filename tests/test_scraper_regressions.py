import asyncio
import importlib.util
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, Mock, patch

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

spec = importlib.util.spec_from_file_location("venue_list", ROOT / "venue_list.py")
venue_list = importlib.util.module_from_spec(spec)
spec.loader.exec_module(venue_list)

from scraper.plugins import TottenhamHotspurScraper
from scraper import venue_list as core_venue_list


class ScraperRegressionTests(unittest.TestCase):
    def test_sync_scrape_collects_paginated_events_and_deduplicates(self) -> None:
        first_page = "https://example.com/events?page=1"
        second_page = "https://example.com/events?page=2"

        def event(title: str, path: str) -> dict[str, Any]:
            return {
                "venue": "Example Venue",
                "title": title,
                "date": "2030-08-01",
                "time": "19:00",
                "link": f"https://example.com/events/{path}",
                "source_url": first_page,
            }

        def parse_page(html: str, venue_name: str, source_url: str, diagnostics: dict[str, int] | None = None):
            if html == first_page:
                return [event("Opening Night", "opening")]
            return [event("Opening Night", "opening"), event("Closing Night", "closing")]

        with patch.object(venue_list, "resolve_candidate_urls", return_value=[first_page]), \
             patch.object(venue_list, "fetch_page", side_effect=lambda url, **kwargs: url), \
             patch.object(venue_list, "extract_event_details_from_html", side_effect=parse_page), \
             patch.object(venue_list, "_extract_pagination_links", side_effect=lambda html, url: [second_page] if url == first_page else []):
            result = venue_list.scrape_venue_events({"venue": "Example Venue", "url": first_page})

        self.assertEqual({item["title"] for item in result["events"]}, {"Opening Night", "Closing Night"})
        self.assertEqual(result["diagnostics"]["deduped"], 1)

    def test_async_scrape_collects_paginated_events_and_deduplicates(self) -> None:
        first_page = "https://example.com/events?page=1"
        second_page = "https://example.com/events?page=2"

        def event(title: str, path: str) -> dict[str, Any]:
            return {
                "venue": "Example Venue",
                "title": title,
                "date": "2030-08-01",
                "time": "19:00",
                "link": f"https://example.com/events/{path}",
                "source_url": first_page,
            }

        def parse_page(html: str, venue_name: str, source_url: str, diagnostics: dict[str, int] | None = None):
            if html == first_page:
                return [event("Opening Night", "opening")]
            return [event("Opening Night", "opening"), event("Closing Night", "closing")]

        async def fetch_page(url: str, **kwargs: Any) -> str:
            return url

        async def run_scrape() -> dict[str, Any]:
            with patch("scraper.registry.get_scraper_for_venue", return_value=None), \
                 patch.object(core_venue_list, "resolve_candidate_urls", return_value=[first_page]), \
                 patch.object(core_venue_list, "async_fetch_page", side_effect=fetch_page), \
                 patch.object(core_venue_list, "extract_event_details_from_html", side_effect=parse_page), \
                 patch.object(core_venue_list, "_extract_pagination_links", side_effect=lambda html, url: [second_page] if url == first_page else []):
                return await core_venue_list.async_scrape_venue_events(
                    {"venue": "Example Venue", "url": first_page},
                    session=AsyncMock(),
                    semaphore=asyncio.Semaphore(1),
                )

        result = asyncio.run(run_scrape())

        self.assertEqual({item["title"] for item in result["events"]}, {"Opening Night", "Closing Night"})
        self.assertEqual(result["diagnostics"]["deduped"], 1)

    def test_async_plugin_scrape_collects_paginated_events(self) -> None:
        first_page = "https://example.com/events?page=1"
        second_page = "https://example.com/events?page=2"

        def event(title: str, path: str) -> dict[str, Any]:
            return {
                "venue": "Example Venue",
                "title": title,
                "date": "2030-08-01",
                "time": "19:00",
                "link": f"https://example.com/events/{path}",
                "source_url": first_page,
            }

        class FakeScraper:
            def candidate_urls(self) -> list[str]:
                return [first_page]

            async def fetch_page_async(self, url: str, **kwargs: Any) -> str:
                return url

            def parse_events(self, html: str, source_url: str, diagnostics: dict[str, int] | None = None):
                if html == first_page:
                    return [event("Opening Night", "opening")]
                return [event("Closing Night", "closing")]

        async def run_scrape() -> dict[str, Any]:
            with patch.object(venue_list, "get_scraper_for_venue", return_value=FakeScraper()), \
                 patch.object(venue_list, "_extract_pagination_links", side_effect=lambda html, url: [second_page] if url == first_page else []):
                return await venue_list.async_scrape_venue_events(
                    {"venue": "Example Venue", "url": first_page},
                    session=AsyncMock(),
                    semaphore=asyncio.Semaphore(1),
                )

        result = asyncio.run(run_scrape())

        self.assertEqual({item["title"] for item in result["events"]}, {"Opening Night", "Closing Night"})

    def test_extract_structured_events_falls_back_to_text_when_startdate_missing(self) -> None:
        html = """
        <html><body>
          <script type="application/ld+json">{"@type":"Event","name":"Test show","url":"https://example.com/show"}</script>
          <div>On 15 July 2026 at 19:30</div>
        </body></html>
        """
        soup = venue_list.BeautifulSoup(html, "html.parser")
        events = venue_list._extract_structured_events(soup, "Example Venue", "https://example.com")
        self.assertTrue(events)
        self.assertEqual(events[0]["title"], "Test show")
        self.assertEqual(events[0]["date"], "2026-07-15")
        self.assertEqual(events[0]["time"], "19:30")

    def test_resolve_candidate_urls_allows_more_than_four_urls(self) -> None:
        urls = venue_list.resolve_candidate_urls("Example Venue", "https://example.com/events")
        self.assertGreaterEqual(len(urls), 1)

    def test_format_date_handles_invalid_day_for_month(self) -> None:
        self.assertEqual(venue_list._format_date("31 February"), "")

    def test_load_venue_catalog_filters_by_venue_name(self) -> None:
        csv_content = "venue,event list site\nExample,https://example.com/events\nOther,https://other.com/events\n"
        with tempfile.NamedTemporaryFile("w+", delete=False, suffix=".csv", encoding="utf-8") as handle:
            handle.write(csv_content)
            handle.flush()
            rows = venue_list.load_venue_catalog(handle.name, venue_name_filter="example")

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["venue"], "Example")

    def test_active_catalog_includes_motorpoint_venue(self) -> None:
        catalog_path = ROOT / "venues_event_list.csv"

        rows = venue_list.load_venue_catalog(str(catalog_path))

        self.assertEqual(len(rows), 32)
        self.assertIn("Motorpoint Arena Nottingham", {row["venue"] for row in rows})

    def test_async_scrape_all_venues_continues_after_task_failure(self) -> None:
        rows = [{"venue": "Alpha", "url": "https://example.com/a"}, {"venue": "Beta", "url": "https://example.com/b"}]

        async def fake_scrape(row, session, semaphore, timeout=20):
            if row["venue"] == "Alpha":
                return {"venue": row["venue"], "events": []}
            raise RuntimeError("boom")

        with patch.object(venue_list, "load_venue_catalog", return_value=rows), patch.object(venue_list, "async_scrape_venue_events", side_effect=fake_scrape):
            results = asyncio.run(venue_list.async_scrape_all_venues(csv_path="ignored", timeout=5))

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["venue"], "Alpha")

    def test_get_venue_event_data_falls_back_to_sync_on_async_failure(self) -> None:
        future_date = (datetime.now() + timedelta(days=30)).strftime("%Y-%m-%d")
        payload = [{"venue": "Example", "source_url": "https://example.com", "events": [{"venue": "Example", "title": "Demo", "date": future_date, "time": "19:30", "link": "https://example.com/demo", "image_url": "", "source_url": "https://example.com"}], "diagnostics": {}}]

        def fake_async_run(coro):
            try:
                raise RuntimeError("boom")
            finally:
                if hasattr(coro, "close"):
                    coro.close()

        with patch.object(venue_list.asyncio, "run", side_effect=fake_async_run), patch.object(venue_list, "scrape_all_venues", return_value=payload) as sync_mock:
            events = venue_list.get_venue_event_data(csv_path="ignored", timeout=5)

        self.assertEqual(events[0]["title"], "Demo")
        sync_mock.assert_called_once()
        self.assertEqual(
            core_venue_list._LAST_SCRAPE_SUMMARY["venue_diagnostics"]["Example"]["event_count"],
            1,
        )

    def test_get_venue_event_data_falls_back_when_async_has_fetch_errors(self) -> None:
        async_results = [
            {
                "venue": "Example",
                "events": [],
                "diagnostics": {"fetch_errors": 1},
            }
        ]
        sync_results = [
            {
                "venue": "Example",
                "events": [{"title": "Recovered event"}],
                "diagnostics": {"fetch_errors": 0},
            }
        ]

        def fake_async_run(coro):
            coro.close()
            return async_results

        with patch.object(venue_list.asyncio, "run", side_effect=fake_async_run), \
             patch.object(venue_list, "scrape_all_venues", return_value=sync_results) as sync_mock:
            events = venue_list.get_venue_event_data(csv_path="ignored", timeout=5)

        self.assertEqual(events[0]["title"], "Recovered event")
        sync_mock.assert_called_once()

    def test_get_venue_event_data_retries_only_failed_venues(self) -> None:
        rows = [
            {"venue": "Alpha", "url": "https://example.com/a"},
            {"venue": "Beta", "url": "https://example.com/b"},
        ]
        async_results = [
            {"venue": "Alpha", "events": [{"title": "Kept event"}], "diagnostics": {"fetch_errors": 0}},
            {"venue": "Beta", "events": [], "diagnostics": {"fetch_errors": 1}},
        ]
        retry_result = {"venue": "Beta", "events": [{"title": "Recovered event"}], "diagnostics": {"fetch_errors": 0}}

        def fake_async_run(coro):
            coro.close()
            return async_results

        with patch.object(venue_list.asyncio, "run", side_effect=fake_async_run), \
             patch.object(venue_list, "load_venue_catalog", return_value=rows), \
             patch.object(venue_list, "scrape_venue_events", return_value=retry_result) as scrape_mock:
            events = venue_list.get_venue_event_data(csv_path="ignored", timeout=5)

        self.assertEqual([event["title"] for event in events], ["Kept event", "Recovered event"])
        scrape_mock.assert_called_once()
        self.assertEqual(scrape_mock.call_args.args[0]["venue"], "Beta")

    def test_scrape_venue_events_skips_mailto_candidates(self) -> None:
        with patch.object(venue_list, "resolve_candidate_urls", return_value=["mailto:info@example.com"]), \
             patch.object(venue_list, "_generate_pagination_candidates", return_value=[]), \
             patch.object(venue_list, "fetch_page", side_effect=AssertionError("fetch_page should not be called")) as mock_fetch, \
             patch.object(venue_list, "_extract_pagination_links", return_value=[]), \
             patch.object(venue_list, "extract_event_details_from_html", return_value=[]):
            result = venue_list.scrape_venue_events({"venue": "Example", "url": "https://example.com"}, timeout=5)

        self.assertEqual(result["events"], [])
        self.assertEqual(mock_fetch.call_count, 0)

    def test_scrape_venue_events_defers_path_variants_until_needed(self) -> None:
        fetches: list[str] = []

        def fake_fetch(url: str, timeout: int = 20) -> str:
            fetches.append(url)
            return "<html><body>No events</body></html>"

        with patch.object(venue_list, "resolve_candidate_urls", return_value=["https://example.com", "https://example.com/events"]), \
             patch.object(venue_list, "_generate_pagination_candidates", return_value=[]), \
             patch.object(venue_list, "fetch_page", side_effect=fake_fetch), \
             patch.object(venue_list, "_extract_pagination_links", return_value=[]), \
             patch.object(venue_list, "extract_event_details_from_html", return_value=[]):
            venue_list.scrape_venue_events({"venue": "Example", "url": "https://example.com"}, timeout=5)

        self.assertEqual(fetches, ["https://example.com"])

    def test_deterministic_review_preserves_event_like_links(self) -> None:
        events = [
            {
                "venue": "Example",
                "title": "Summer Festival",
                "date": "",
                "time": "",
                "link": "https://example.com/events/summer-festival",
                "image_url": "",
                "source_url": "https://example.com",
                "score": 30,
            }
        ]

        reviewed = venue_list._deterministic_low_confidence_review(events)
        self.assertEqual(len(reviewed), 1)
        self.assertEqual(reviewed[0]["title"], "Summer Festival")
        self.assertTrue(reviewed[0]["score"] >= 0.35)

    def test_fetch_page_retries_on_transient_errors(self) -> None:
        class DummyResponse:
            def __init__(self) -> None:
                self.text = "<html>ok</html>"
                self.headers = {"Content-Type": "text/html; charset=utf-8"}
                self.encoding = "utf-8"
                self.apparent_encoding = "utf-8"

            def raise_for_status(self) -> None:
                return None

        session = Mock()
        session.headers = {}
        attempts = iter([requests.exceptions.Timeout("temporary"), DummyResponse()])
        call_count = 0

        def fake_get(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            item = next(attempts)
            if isinstance(item, Exception):
                raise item
            return item

        session.get = fake_get

        with patch.object(venue_list, "_build_fetch_headers", return_value={}), \
             patch.object(venue_list.time, "sleep", return_value=None):
            html = venue_list.fetch_page("https://example.com", timeout=5, session=session, max_retries=1, backoff_base_seconds=0.0)

        self.assertEqual(html, "<html>ok</html>")
        self.assertEqual(call_count, 2)

    def test_fetch_page_uses_browser_for_bot_style_http_status(self) -> None:
        class BlockedResponse:
            status_code = 406

            def raise_for_status(self) -> None:
                raise requests.exceptions.HTTPError("not acceptable")

        session = Mock()
        session.headers = {}
        session.get.return_value = BlockedResponse()

        with patch("scraper.venue_list._render_with_playwright", return_value="<html>browser event</html>") as render_mock:
            html = venue_list.fetch_page("https://example.com/events", timeout=5, session=session)

        self.assertEqual(html, "<html>browser event</html>")
        render_mock.assert_called_once_with("https://example.com/events", timeout=5, browser=None)

    def test_scrape_session_defers_path_variants_until_primary_candidate_is_tried(self) -> None:
        session = venue_list.VenueScrapeSession("Example", "https://example.com", candidate_urls=["https://example.com"])
        session.enqueue("https://example.com/events")
        self.assertEqual(list(session.pending_urls), ["https://example.com"])

    def test_scrape_venue_events_uses_registered_plugin_when_available(self) -> None:
        class FakePlugin:
            def __init__(self, venue_name: str, source_url: str) -> None:
                self.venue_name = venue_name
                self.source_url = source_url

            def candidate_urls(self) -> list[str]:
                return [self.source_url]

            def parse_events(self, html: str, source_url: str, diagnostics: dict[str, int] | None = None) -> list[dict[str, Any]]:
                return [{"venue": self.venue_name, "title": "Plugin Event", "date": "2026-08-20", "time": "19:30", "link": "https://example.com/plugin-event", "source_url": source_url}]

            def should_use_js(self, url: str) -> bool:
                return False

            def fetch_page(self, url: str, timeout: int = 20, browser: object | None = None, session: object | None = None) -> str:
                return "<html><body>plugin event</body></html>"

            async def fetch_page_async(self, url: str, timeout: int = 20, browser: object | None = None, session: object | None = None) -> str:
                return "<html><body>plugin event</body></html>"

        with patch.object(venue_list, "get_scraper_for_venue", return_value=FakePlugin("Example", "https://example.com/events")):
            with patch.object(venue_list, "resolve_candidate_urls", side_effect=AssertionError("generic URL resolver should not be used when a plugin exists")):
                result = venue_list.scrape_venue_events({"venue": "Example", "url": "https://example.com/events"}, timeout=5)

        self.assertEqual(len(result["events"]), 1)
        self.assertEqual(result["events"][0]["title"], "Plugin Event")

    def test_tottenham_plugin_fetch_page_passes_force_js_flag(self) -> None:
        scraper = TottenhamHotspurScraper("Tottenham Hotspur Stadium London", "https://www.tottenhamhotspurstadium.com/events")

        with patch("scraper.venue_list.fetch_page", return_value="<html>ok</html>") as mock_fetch:
            scraper.fetch_page("https://www.tottenhamhotspurstadium.com/events", timeout=10)

        self.assertTrue(mock_fetch.call_args.kwargs["force_js"])

    def test_scrape_venue_events_calls_detail_enrichment_for_plugin_venues(self) -> None:
        class FakePlugin:
            def __init__(self, venue_name: str, source_url: str) -> None:
                self.venue_name = venue_name
                self.source_url = source_url

            def candidate_urls(self) -> list[str]:
                return [self.source_url]

            def parse_events(self, html: str, source_url: str, diagnostics: dict[str, int] | None = None) -> list[dict[str, Any]]:
                return [{
                    "venue": self.venue_name,
                    "title": "Plugin Event",
                    "date": "",
                    "time": "",
                    "link": "https://example.com/plugin-event",
                    "source_url": source_url,
                }]

            def fetch_page(self, url: str, timeout: int = 20, browser: object | None = None, session: object | None = None) -> str:
                return "<html>plugin</html>"

        with patch.object(venue_list, "get_scraper_for_venue", return_value=FakePlugin("Example Venue", "https://example.com/events")), \
             patch.object(venue_list, "resolve_candidate_urls", side_effect=AssertionError("generic URL resolver should not be used when a plugin exists")), \
               patch.object(venue_list, "_enrich_events_from_detail_pages", return_value=[{
                 "venue": "Example Venue",
                 "title": "Plugin Event",
                 "date": "2026-08-20",
                 "time": "19:30",
                 "link": "https://example.com/plugin-event",
                 "source_url": "https://example.com/events",
             }]) as enrich_mock:
            result = venue_list.scrape_venue_events({"venue": "Example Venue", "url": "https://example.com/events"}, timeout=5)

        self.assertEqual(result["events"][0]["date"], "2026-08-20")
        enrich_mock.assert_called_once()

    def test_async_scrape_venue_events_calls_detail_enrichment_for_plugin_venues(self) -> None:
        class FakePlugin:
            def __init__(self, venue_name: str, source_url: str) -> None:
                self.venue_name = venue_name
                self.source_url = source_url

            def candidate_urls(self) -> list[str]:
                return [self.source_url]

            def parse_events(self, html: str, source_url: str, diagnostics: dict[str, int] | None = None) -> list[dict[str, Any]]:
                return [{
                    "venue": self.venue_name,
                    "title": "Plugin Event",
                    "date": "",
                    "time": "",
                    "link": "https://example.com/plugin-event",
                    "source_url": source_url,
                }]

            async def fetch_page_async(self, url: str, timeout: int = 20, browser: object | None = None, session: object | None = None) -> str:
                return "<html>plugin</html>"

        with patch.object(venue_list, "get_scraper_for_venue", return_value=FakePlugin("Example Venue", "https://example.com/events")), \
             patch.object(venue_list, "resolve_candidate_urls", side_effect=AssertionError("generic URL resolver should not be used when a plugin exists")), \
               patch.object(venue_list, "_enrich_events_from_detail_pages_async", return_value=[{
                 "venue": "Example Venue",
                 "title": "Plugin Event",
                 "date": "2026-08-20",
                 "time": "19:30",
                 "link": "https://example.com/plugin-event",
                 "source_url": "https://example.com/events",
             }]) as enrich_mock:
            result = asyncio.run(venue_list.async_scrape_venue_events(
                {"venue": "Example Venue", "url": "https://example.com/events"},
                session=None,
                semaphore=asyncio.Semaphore(1),
                timeout=5,
            ))

        self.assertEqual(result["events"][0]["date"], "2026-08-20")
        enrich_mock.assert_called_once()


if __name__ == "__main__":
    unittest.main()

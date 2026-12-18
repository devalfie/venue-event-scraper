from __future__ import annotations

from typing import Any

from ..base_scraper import VenueScraper


class SampleVenueScraper(VenueScraper):
    def candidate_urls(self) -> list[str]:
        return [self.source_url]

    def parse_events(self, html: str, source_url: str, diagnostics: dict[str, int] | None = None) -> list[dict[str, Any]]:
        from ..venue_list import extract_event_details_from_html

        return extract_event_details_from_html(html, self.venue_name, source_url, diagnostics=diagnostics)

    def fetch_page(self, url: str, timeout: int = 20, browser: Any | None = None, session: Any | None = None) -> str:
        from ..venue_list import fetch_page

        return fetch_page(url, timeout=timeout, browser=browser, session=session, venue_name=self.venue_name)

    async def fetch_page_async(self, url: str, timeout: int = 20, browser: Any | None = None, session: Any | None = None) -> str:
        from ..venue_list import async_fetch_page

        return await async_fetch_page(url, timeout=timeout, session=session, browser=browser, venue_name=self.venue_name)

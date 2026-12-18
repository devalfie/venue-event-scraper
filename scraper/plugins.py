"""Venue-specific scraper plugins for difficult event calendars."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

from .base_scraper import VenueScraper


class ResilientVenueScraper(VenueScraper):
    """Fallback plugin for rendered venue calendars with stable event links."""

    def __init__(
        self,
        venue_name: str,
        source_url: str,
        helper_source: Any | None = None,
        paths: tuple[str, ...] = (),
        force_js: bool = False,
    ) -> None:
        super().__init__(venue_name, source_url, helper_source=helper_source)
        self.paths = paths
        self.force_js = force_js

    def candidate_urls(self) -> list[str]:
        urls = [self.source_url]
        parsed = urlparse(self.source_url)
        base = f"{parsed.scheme}://{parsed.netloc}"
        for path in self.paths:
            candidate = f"{base}{path}" if path.startswith("?") else f"{base}/{path.lstrip('/')}"
            if candidate.rstrip("/") == self.source_url.rstrip("/"):
                continue
            if candidate not in urls:
                urls.append(candidate)
        return urls

    def should_use_js(self, url: str) -> bool:
        return self.force_js

    def _helpers(self) -> tuple[Any, ...]:
        from .generic_scraper import _load_helpers_from_source

        return _load_helpers_from_source(self.helper_source)

    def parse_events(
        self, html: str, source_url: str, diagnostics: dict[str, int] | None = None
    ) -> list[dict[str, Any]]:
        if not html:
            return []

        _, _, _, _, extract_events, _ = self._helpers()
        events = extract_events(html, self.venue_name, source_url, diagnostics=diagnostics)

        from bs4 import BeautifulSoup
        from .venue_list import _absolute_url, _format_date, _extract_time_from_text, _postprocess_events

        soup = BeautifulSoup(html, "html.parser")
        fallback_events: list[dict[str, Any]] = []
        card_selectors = (
            "[data-event-id]",
            "[class*='event-card']",
            "[class*='event_card']",
            "[class*='event-item']",
            "[class*='event_item']",
            "[class*='event-listing']",
            "[class*='w-event']",
            "article",
            "li",
        )

        for card in soup.select(",".join(card_selectors)):
            link = card.find("a", href=True)
            if not link or not re.search(r"/(event|events|whats-on|whatson|show|concert)", link["href"], re.I):
                continue

            title_element = (
                card.select_one("[class*='title']")
                or card.select_one("[class*='name']")
                or card.find(["h1", "h2", "h3", "h4", "h5", "h6"])
            )
            title = title_element.get_text(" ", strip=True) if title_element else link.get_text(" ", strip=True)
            if not title or re.match(r"^(more info|buy tickets?|learn more|view details)$", title, re.I):
                continue

            date_element = card.select_one("[class*='date'], [data-date], time")
            text = card.get_text(" ", strip=True)
            if date_element and (date_element.get("datetime") or date_element.get("data-date")):
                text = f"{date_element.get('datetime') or date_element.get('data-date')} {text}"
            date_match = re.search(
                r"(?:[A-Za-z]{3,12}\s+)?\d{1,2}\s+(?:-|/)?\s*[A-Za-z]{3,12},?\s+20\d{2}|"
                r"[A-Za-z]{3,12}\s+\d{1,2}(?:st|nd|rd|th)?(?:,|-)?\s+20\d{2}",
                text,
                re.I,
            )
            date = _format_date(date_match.group(0)) if date_match else ""
            fallback_events.append(
                {
                    "venue": self.venue_name,
                    "title": title,
                    "date": date,
                    "time": _extract_time_from_text(text),
                    "link": _absolute_url(link["href"], source_url),
                    "image_url": "",
                    "source_url": source_url,
                }
            )

        if fallback_events:
            return _postprocess_events(fallback_events, self.venue_name, source_url, diagnostics=diagnostics)
        return events

    def fetch_page(
        self, url: str, timeout: int = 20, browser: Any | None = None, session: Any | None = None
    ) -> str:
        from .venue_list import fetch_page

        return fetch_page(
            url,
            timeout=timeout,
            browser=browser,
            session=session,
            venue_name=self.venue_name,
            force_js=self.should_use_js(url),
        )

    async def fetch_page_async(
        self, url: str, timeout: int = 20, browser: Any | None = None, session: Any | None = None
    ) -> str:
        from .venue_list import async_fetch_page

        return await async_fetch_page(
            url,
            timeout=timeout,
            session=session,
            browser=browser,
            venue_name=self.venue_name,
            force_js=self.should_use_js(url),
        )


class CoOpLiveScraper(ResilientVenueScraper):
    def __init__(self, venue_name: str, source_url: str, helper_source: Any | None = None) -> None:
        super().__init__(
            venue_name,
            source_url,
            helper_source,
            ("events?itemsPerPage=27", "events?page=2", "events?page=3", "whats-on"),
            force_js=True,
        )

    def parse_events(
        self, html: str, source_url: str, diagnostics: dict[str, int] | None = None
    ) -> list[dict[str, Any]]:
        events = super().parse_events(html, source_url, diagnostics=diagnostics)
        if events:
            return events
        return _parse_schedule_links(
            html,
            self.venue_name,
            source_url,
            r"/events/[^\"?#]+",
            diagnostics=diagnostics,
        )


class MotorpointArenaScraper(ResilientVenueScraper):
    def __init__(self, venue_name: str, source_url: str, helper_source: Any | None = None) -> None:
        super().__init__(venue_name, source_url, helper_source, ("", "whats-on"), force_js=True)

    def candidate_urls(self) -> list[str]:
        return [
            self.source_url,
            "https://motorpointarenanottingham.com/",
            "https://motorpointarenanottingham.com/whats-on/",
        ]

    def parse_events(
        self, html: str, source_url: str, diagnostics: dict[str, int] | None = None
    ) -> list[dict[str, Any]]:
        return _parse_schedule_links(
            html,
            self.venue_name,
            source_url,
            r"tickets\.motorpointarenanottingham\.com/shows/show\.aspx",
            diagnostics=diagnostics,
        )


class EventCardVenueScraper(ResilientVenueScraper):
    def __init__(self, venue_name: str, source_url: str, helper_source: Any | None = None) -> None:
        super().__init__(venue_name, source_url, helper_source, ("events", "whats-on"), force_js=True)

    def parse_events(
        self, html: str, source_url: str, diagnostics: dict[str, int] | None = None
    ) -> list[dict[str, Any]]:
        return _parse_schedule_links(
            html,
            self.venue_name,
            source_url,
            r"/(?:event|events)/[^\"?#]+",
            diagnostics=diagnostics,
        )


class StandardEventsWhatsOnScraper(ResilientVenueScraper):
    def __init__(self, venue_name: str, source_url: str, helper_source: Any | None = None) -> None:
        super().__init__(venue_name, source_url, helper_source, ("events", "whats-on"), force_js=True)


class TottenhamHotspurScraper(StandardEventsWhatsOnScraper):
    pass


class FirstDirectArenaScraper(StandardEventsWhatsOnScraper):
    pass


class LowCountVenueScraper(StandardEventsWhatsOnScraper):
    pass


def _parse_schedule_links(
    html: str,
    venue_name: str,
    source_url: str,
    href_pattern: str,
    diagnostics: dict[str, int] | None = None,
) -> list[dict[str, Any]]:
    from bs4 import BeautifulSoup
    from .venue_list import _absolute_url, _format_date, _extract_time_from_text, _postprocess_events

    soup = BeautifulSoup(html, "html.parser")
    events: list[dict[str, Any]] = []
    date_pattern = re.compile(
        r"(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\w*\s+\d{1,2}\s+[A-Za-z]{3,12}(?:\s+20\d{2})?"
        r"|\d{1,2}\s+[A-Za-z]{3,12}\s+20\d{2}"
        r"|[A-Za-z]{3,12}\s+\d{1,2}",
        re.I,
    )
    for anchor in soup.select(f'a[href*="/event/"], a[href*="/events/"], a[href*="/shows/show.aspx"]'):
        href = str(anchor.get("href") or "")
        if not re.search(href_pattern, href, re.I):
            continue
        text = anchor.get_text(" ", strip=True)
        context = text
        parent = anchor.parent
        for _ in range(3):
            if parent is None:
                break
            context = f"{context} {parent.get_text(' ', strip=True)}"
            parent = parent.parent
        date_match = date_pattern.search(context)
        if not date_match:
            continue
        date_text = _format_date(date_match.group(0))
        title = text[: date_match.start()].strip(" -|:")
        title = re.sub(r"\s+(?:INFO\s*&\s*TICKETS|BOOK\s+NOW)$", "", title, flags=re.I).strip()
        title = re.sub(r"\s+Multiple times$", "", title, flags=re.I).strip()
        if not title:
            continue
        events.append(
            {
                "venue": venue_name,
                "title": title,
                "date": date_text,
                "time": _extract_time_from_text(text),
                "link": _absolute_url(href, source_url),
                "image_url": "",
                "source_url": source_url,
            }
        )
    return _postprocess_events(events, venue_name, source_url, diagnostics=diagnostics)



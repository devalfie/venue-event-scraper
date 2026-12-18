"""Venue event scraping and data handling module.

This module provides comprehensive event scraping, parsing, and persistence
functionality for venue event calendars. It handles:
- Structured data extraction (JSON-LD, schema.org)
- HTML parsing with venue-specific selectors
- Event deduplication and normalization
- Pagination discovery
- CSV/JSON export with review queue integration
- ICS calendar generation
"""

from __future__ import annotations

import asyncio
import csv
import hashlib
import json
import re
import time
import uuid
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup
import aiohttp
import requests

from config import LOGGER, SETTINGS
from scraper.confidence import apply_confidence
from scraper.database import get_cached_page, record_scrape_run, replace_events, save_cached_page
from scraper.local_ai import normalize_confidence

SCRAPER_VERSION = "0.2.0"
PAGE_CACHE_PARSER_VERSION = f"scraper-{SCRAPER_VERSION}"
_MAX_PAGINATION_PAGES = 20
from venue_config import (
    VENUE_SELECTORS,
    _normalize_name,
    get_selectors_for_venue,
    get_fallback_urls,
)

try:
    from scraper.registry import get_scraper_for_venue
except ImportError:
    get_scraper_for_venue = None

try:
    from scraper.review_queue import load_review_queue
except ImportError:
    load_review_queue = None


# Junk phrases and patterns that indicate navigation/UI elements rather than events
JUNK_PHRASES = {
    "read more",
    "buy ticket",
    "tickets",
    "premium experience",
    "app",
    "whatsapp",
    "navigation",
    "category",
    "january",
    "february",
    "march",
    "april",
    "may",
    "june",
    "july",
    "august",
    "september",
    "october",
    "november",
    "december",
    "mon",
    "tue",
    "wed",
    "thu",
    "fri",
    "sat",
    "sun",
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
    "menu",
    "search",
    "filter",
    "sort",
    "load more",
    "see all",
    "show more",
    "view all",
    "get directions",
    "google play",
    "apple",
    "ios",
    "android",
    "download",
    "music/show",
    "app store",
    "virtual tour",
    "virtual tours",
    "events & tickets",
}

_LAST_SCRAPE_SUMMARY: dict[str, Any] = {
    "duration_seconds": 0.0,
    "venues_attempted": 0,
    "venues_succeeded": 0,
    "fetch_errors": 0,
    "venue_diagnostics": {},
    "updated_at": None,
}


def _build_venue_diagnostics(results: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    diagnostics_by_venue = {}
    for result in results:
        venue = str(result.get("venue") or "Unknown venue")
        diagnostics = dict(result.get("diagnostics") or {})
        diagnostics["event_count"] = len(result.get("events") or [])
        diagnostics_by_venue[venue] = diagnostics
    return diagnostics_by_venue


def _is_recent_scrape_summary() -> bool:
    """Return True when the summary reflects a recent scrape run."""
    updated_at = _LAST_SCRAPE_SUMMARY.get("updated_at")
    if not updated_at:
        return False

    try:
        updated = datetime.fromisoformat(str(updated_at).replace("Z", "+00:00"))
    except ValueError:
        return False

    return (datetime.now(timezone.utc) - updated).total_seconds() <= 300

# CTA phrases that should not be treated as event titles
CTA_PHRASES = {
    "more info",
    "more information",
    "learn more",
    "read more",
    "see details",
    "view details",
    "buy now",
    "get tickets",
    "register",
    "sign up",
    "subscribe",
    "follow",
    "share",
}

# Month patterns for date parsing
MONTH_PATTERNS = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "apr": 4,
    "jun": 6,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "oct": 10,
    "nov": 11,
    "dec": 12,
}


class VenueScrapeSession:
    """Manages URL scraping queue and deduplication for a venue."""

    def __init__(self, venue_name: str, source_url: str, candidate_urls: list[str] | None = None) -> None:
        self.venue_name = venue_name
        self.source_url = source_url
        self.primary_url = candidate_urls[0] if candidate_urls and len(candidate_urls) > 0 else source_url
        self.pending_urls: list[str] = list(candidate_urls) if candidate_urls else []
        self.scraped_urls: set[str] = set()
        self.events: list[dict[str, Any]] = []
        self.diagnostics: dict[str, int] = {
            "html_candidates": 0,
            "structured_candidates": 0,
            "rejected": 0,
            "deduped": 0,
            "fetch_errors": 0,
        }

    def enqueue(self, url: str) -> None:
        """Add a URL to the pending queue if not already scraped."""
        if not url:
            return
        if self.primary_url and url != self.primary_url and self.primary_url in self.pending_urls and self.primary_url not in self.scraped_urls:
            return
        if url in self.scraped_urls or url in self.pending_urls:
            return
        self.pending_urls.append(url)

    def mark_scraped(self, url: str) -> None:
        """Mark a URL as having been processed."""
        self.scraped_urls.add(url)

    def add_events(self, events: list[dict[str, Any]]) -> None:
        """Add events to the session."""
        self.events.extend(events)


def _extract_time_from_text(text: str) -> str:
    """Extract a time like 19:30 or 6:00 PM from free-form text."""
    if not text:
        return ""

    patterns = [
        r"(\d{1,2}:\d{2}\s?(?:am|pm)?)",
        r"(\d{1,2}\.\d{2}\s?(?:am|pm)?)",
        r"(\d{1,2}\s*:\s*\d{2})",
    ]

    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if not match:
            continue

        raw = match.group(1).strip().replace(".", ":")
        raw = re.sub(r"\s+", "", raw)
        raw = raw.upper()

        if re.fullmatch(r"\d{1,2}:\d{2}(?:AM|PM)?", raw):
            if raw.endswith(("AM", "PM")):
                period = raw[-2:]
                digits = raw[:-2]
                hour_str, minute_str = digits.split(":")
                hour = int(hour_str)
                minute = int(minute_str)
                if period == "PM" and hour != 12:
                    hour += 12
                if period == "AM" and hour == 12:
                    hour = 0
                return f"{hour:02d}:{minute:02d}"
            hour_str, minute_str = raw.split(":")
            return f"{int(hour_str):02d}:{int(minute_str):02d}"

    return ""


def _normalize_title(title: str) -> str:
    """Normalize title for comparison and deduplication."""
    if not title:
        return ""
    # Remove common punctuation, normalize whitespace, convert to lower
    normalized = re.sub(r"[!?\s]+$", "", title).strip().lower()
    # Remove special characters but keep alphanumeric and spaces
    normalized = re.sub(r"[^a-z0-9\s]", "", normalized)
    # Collapse multiple spaces
    normalized = re.sub(r"\s+", " ", normalized)
    return normalized


def _absolute_url(url: str, base_url: str) -> str:
    """Convert relative URLs to absolute based on base URL."""
    if not url or not base_url:
        return url

    # Handle protocol-relative URLs
    if url.startswith("//"):
        parsed_base = urlparse(base_url)
        return f"{parsed_base.scheme}:{url}"

    # Use urljoin for standard relative/absolute URL resolution
    return urljoin(base_url, url)


def _is_fetchable_url(url: str) -> bool:
    """Check if a URL is fetchable (not mailto, tel, etc)."""
    if not url:
        return False
    return not any(url.startswith(prefix) for prefix in ["mailto:", "tel:", "javascript:", "data:"])


NAVIGATION_TITLE_PATTERNS = (
    "accessibility",
    "ad choices",
    "book arena",
    "business events",
    "contact",
    "cookie",
    "directions",
    "eat & drink",
    "events",
    "event calendar",
    "events & tickets",
    "faq",
    "foundation",
    "getting here",
    "google play",
    "home",
    "locate in the arena",
    "privacy",
    "programme areas",
    "safe events",
    "skip to",
    "sitemap",
    "sport",
    "terms",
    "the arena",
    "the stockholm live app",
    "venue info",
    "venue virtual tours",
    "your visit",
)


def _is_event_link(link: str) -> bool:
    if not link:
        return False
    return bool(re.search(r"/(?:event|events|evenemang|show|shows|concert|gig|ticket|whats-on|whatson)(?:/|$|[?#])", link, re.I))


def _is_navigation_candidate(title: str, link: str, date: str = "") -> bool:
    normalized_title = re.sub(r"\s+", " ", title.strip().lower())
    if not normalized_title:
        return True
    if normalized_title in {"en", "english", "sv", "sverige"}:
        return True
    if any(pattern in normalized_title for pattern in NAVIGATION_TITLE_PATTERNS):
        return True
    return False


def _build_fetch_headers() -> dict[str, str]:
    """Build HTTP headers for page fetches."""
    return {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"
    }


def _should_retry_with_browser(status_code: int) -> bool:
    return status_code in {403, 406, 429, 451, 503}


def _render_with_playwright(url: str, timeout: int = 20, browser: Any | None = None) -> str | None:
    """Render a page with Playwright when JS-generated content is required."""
    owns_browser = browser is None
    playwright_context = None
    if owns_browser:
        try:
            from playwright.sync_api import sync_playwright
        except Exception:
            return None

    try:
        playwright_context = sync_playwright() if owns_browser else None
        playwright = playwright_context.__enter__() if playwright_context else None
        active_browser = browser or playwright.chromium.launch(headless=True)
        page = active_browser.new_page(user_agent=_build_fetch_headers()["User-Agent"])
        render_timeout_ms = max(timeout * 1000, 5000)
        page.goto(url, wait_until="domcontentloaded", timeout=render_timeout_ms)
        page.wait_for_timeout(min(1500, render_timeout_ms // 3))
        try:
            page.wait_for_function(
                "document.title && !document.title.toLowerCase().includes('establishing a secure connection')",
                timeout=min(render_timeout_ms, 5000),
            )
        except Exception:
            LOGGER.debug(f"Challenge page did not resolve for {url}")
        html = page.content()
        page.close()
        if owns_browser:
            active_browser.close()
            playwright_context.__exit__(None, None, None)
        return html
    except Exception as exc:
        LOGGER.debug(f"Playwright render failed for {url}: {exc}")
        if owns_browser and playwright_context:
            playwright_context.__exit__(type(exc), exc, exc.__traceback__)
        return None


def fetch_page(
    url: str,
    timeout: int = 20,
    session: requests.Session | None = None,
    max_retries: int = 2,
    backoff_base_seconds: float = 1.0,
    venue_name: str | None = None,
    browser: Any | None = None,
    force_js: bool = False,
) -> str:
    """Fetch a single page with retry logic.
    
    Args:
        url: URL to fetch
        timeout: Request timeout in seconds
        session: Requests session object
        max_retries: Number of retry attempts for transient errors
        backoff_base_seconds: Base seconds for exponential backoff
        venue_name: Venue name for logging
        browser: Playwright browser object (unused in basic fetch)
    
    Returns:
        HTML content as string
    
    Raises:
        RuntimeError: If URL is not fetchable or all retries fail
    """
    if not _is_fetchable_url(url):
        raise RuntimeError(f"Unsupported URL: {url}")

    if force_js:
        rendered = _render_with_playwright(url, timeout=timeout, browser=browser)
        if rendered is not None:
            return rendered

    if session is None:
        session = requests.Session()

    headers = session.headers or {}
    headers.update(_build_fetch_headers())

    for attempt in range(max_retries + 1):
        try:
            response = session.get(url, timeout=timeout, headers=headers)
            if _should_retry_with_browser(getattr(response, "status_code", 200)):
                rendered = _render_with_playwright(url, timeout=timeout, browser=browser)
                if rendered:
                    return rendered
            response.raise_for_status()

            # Detect encoding
            if response.encoding is None and response.apparent_encoding:
                response.encoding = response.apparent_encoding or "utf-8"

            return response.text
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as e:
            if attempt < max_retries:
                wait_time = backoff_base_seconds * (2 ** attempt)
                LOGGER.debug(f"Transient error on {url}, retrying in {wait_time}s: {e}")
                time.sleep(wait_time)
            else:
                LOGGER.error(f"Failed to fetch {url} after {max_retries + 1} attempts: {e}")
                raise RuntimeError(f"Failed to fetch {url}: {e}") from e
        except Exception as e:
            LOGGER.error(f"Error fetching {url}: {e}")
            raise RuntimeError(f"Failed to fetch {url}: {e}") from e

    raise RuntimeError(f"Failed to fetch {url}")


async def async_fetch_page(
    url: str,
    timeout: int = 20,
    session: aiohttp.ClientSession | None = None,
    venue_name: str | None = None,
    browser: Any | None = None,
    force_js: bool = False,
) -> str:
    """Fetch a page asynchronously.
    
    Args:
        url: URL to fetch
        timeout: Request timeout in seconds
        session: aiohttp ClientSession
        venue_name: Venue name for logging
        browser: Playwright browser object (unused in basic fetch)
    
    Returns:
        HTML content as string
    """
    if not _is_fetchable_url(url):
        raise RuntimeError(f"Unsupported URL: {url}")

    if force_js:
        rendered = await asyncio.to_thread(_render_with_playwright, url, timeout=timeout, browser=browser)
        if rendered is not None:
            return rendered

    owns_session = session is None
    if owns_session:
        session = aiohttp.ClientSession()

    headers = _build_fetch_headers()

    try:
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=timeout), headers=headers) as response:
            if _should_retry_with_browser(getattr(response, "status", 200)):
                rendered = await asyncio.to_thread(_render_with_playwright, url, timeout=timeout, browser=browser)
                if rendered:
                    return rendered
            if hasattr(response, "raise_for_status"):
                response.raise_for_status()
            return await response.text()
    except asyncio.TimeoutError as e:
        raise RuntimeError(f"Timeout fetching {url}: {e}") from e
    except Exception as e:
        raise RuntimeError(f"Failed to fetch {url}: {e}") from e
    finally:
        if owns_session:
            await session.close()


def _parse_structured_date(date_string: str) -> tuple[str, str]:
    """Parse structured date strings into (date, time) components.
    
    Handles formats like:
    - "2026-08-01"
    - "2026-08-01T19:30"
    - "2026-08-01 19:30"
    - "2026-08-01 to 2026-08-03" -> returns start date
    
    Returns:
        Tuple of (date_string, time_string) in ISO format
    """
    if not date_string or not isinstance(date_string, str):
        return "", ""

    date_string = date_string.strip()

    # Handle date ranges (use start date)
    if " to " in date_string.lower():
        date_string = date_string.split(" to ")[0].strip()

    # Split on common delimiters
    if "T" in date_string:
        parts = date_string.split("T")
        return parts[0].strip(), (parts[1].strip() if len(parts) > 1 else "")
    elif " " in date_string:
        parts = date_string.split(" ")
        if len(parts) >= 2 and ":" in parts[1]:
            return parts[0], parts[1]

    return date_string, ""


def _format_date(date_text: str, year: int | None = None) -> str:
    """Format various date formats into YYYY-MM-DD format.
    
    Handles:
    - "15 July 2026"
    - "July 15, 2026"
    - "15-07-2026"
    - Yearless dates (infers current/next year)
    - Invalid dates (returns empty string)
    
    Args:
        date_text: Date string to format
        year: Optional year override
    
    Returns:
        Date in YYYY-MM-DD format, or empty string if invalid
    """
    if not date_text or not isinstance(date_text, str):
        return ""

    date_text = date_text.strip()
    date_text = re.sub(r"\s*,\s*", ", ", date_text)
    date_text = re.sub(r"^(.*?)(\d{1,2})\s*-\s*\d{1,2}\s+([A-Za-z]{3,9})", r"\1\2 \3", date_text)

    # Extract potential year
    year_match = re.search(r"\b(20\d{2})\b", date_text)
    has_explicit_year = bool(year_match)
    if year_match:
        year = int(year_match.group(1))
    elif year is None:
        # Infer year: use current year, or next year if date has passed
        now = datetime.now()
        year = now.year

    # Try various date parsing patterns
    patterns = [
        (r"(\d{1,2})\s+([a-z]{3,9})\s*,?\s*(\d{4})?", "dmy"),  # 15 July 2026
        (r"([a-z]{3,9})\s+(\d{1,2}),?\s*(\d{4})?", "mdy"),  # July 15, 2026
        (r"(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})", "numeric_dmy"),  # 15/07/2026 or 15-07-26
        (r"(\d{4})[/-](\d{1,2})[/-](\d{1,2})", "ymd"),  # 2026-07-15
    ]

    for pattern, fmt in patterns:
        match = re.search(pattern, date_text, re.IGNORECASE)
        if match:
            try:
                if fmt == "dmy":
                    day, month_str = int(match.group(1)), match.group(2)
                    year_str = match.group(3)
                    if year_str:
                        year = int(year_str)
                    month = MONTH_PATTERNS.get(month_str.lower()[:3], 0)
                    if month == 0:
                        continue
                elif fmt == "mdy":
                    month_str, day = match.group(1), int(match.group(2))
                    year_str = match.group(3)
                    if year_str:
                        year = int(year_str)
                    month = MONTH_PATTERNS.get(month_str.lower()[:3], 0)
                    if month == 0:
                        continue
                elif fmt == "numeric_dmy":
                    day, month, numeric_year = (int(value) for value in match.groups())
                    year = numeric_year + 2000 if numeric_year < 100 else numeric_year
                elif fmt == "ymd":
                    year, month, day = int(match.group(1)), int(match.group(2)), int(match.group(3))

                parsed = datetime(year, month, day).date()
                if not has_explicit_year and parsed < date.today():
                    year += 1

                return f"{year:04d}-{month:02d}-{day:02d}"
            except (ValueError, TypeError):
                continue

    return ""


def _looks_like_silly_title(title: str) -> bool:
    """Check if a title looks like a CTA or junk text rather than an event."""
    if not title:
        return True

    title_lower = title.lower().strip()

    # Check against known junk phrases
    if any(phrase in title_lower for phrase in CTA_PHRASES):
        return True

    # Generic CTA patterns
    if re.match(r"^(more|see|view|read|buy|get|click|find|learn|show|view all)", title_lower):
        return True

    # Too short or generic
    if len(title) < 2 or title.isdigit():
        return True

    return False


def _is_junk_event(event: dict[str, Any]) -> bool:
    """Determine if an event candidate is junk/noise.
    
    Junk events are typically:
    - Navigation/UI elements
    - CTAs (Buy Tickets, More Info)
    - Month/day names
    - Generic UI text
    """
    title = event.get("title", "").lower().strip()

    if not title:
        return True

    # Check against junk phrases
    if any(phrase in title for phrase in JUNK_PHRASES):
        return True

    # Check if it looks like a CTA
    if _looks_like_silly_title(title):
        return True

    # Undated title that isn't a known artist or generic event
    if not event.get("date"):
        # Artist names and generic titles should be kept
        # Navigation elements should be filtered
        if any(nav_term in title for nav_term in ["menu", "category", "filter", "tag"]):
            return True

    return False


def _extract_structured_events(
    soup: BeautifulSoup, venue_name: str, source_url: str
) -> list[dict[str, Any]]:
    """Extract events from JSON-LD structured data in HTML.
    
    Looks for schema.org Event objects in <script type="application/ld+json">
    tags and extracts title, date, time, URL, and image.
    
    Args:
        soup: BeautifulSoup parsed HTML
        venue_name: Venue name for event metadata
        source_url: URL where events were extracted from
    
    Returns:
        List of event dictionaries
    """
    events = []

    # Find all JSON-LD script tags
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "{}")
            
            # Handle @graph structure
            items = []
            if "@graph" in data:
                items = data["@graph"]
            elif isinstance(data, dict):
                items = [data]

            for item in items:
                if not isinstance(item, dict):
                    continue

                if item.get("@type") != "Event":
                    continue

                title = item.get("name", "").strip()
                if not title or _looks_like_silly_title(title):
                    continue

                event_url = item.get("url", "")
                if event_url:
                    event_url = _absolute_url(event_url, source_url)

                image_url = ""
                if "image" in item:
                    img = item["image"]
                    if isinstance(img, str):
                        image_url = img
                    elif isinstance(img, list) and img:
                        image_url = img[0] if isinstance(img[0], str) else ""
                    elif isinstance(img, dict):
                        image_url = img.get("url", "")

                if image_url:
                    image_url = _absolute_url(image_url, source_url)

                date_str = item.get("startDate", "")
                date_text, time_text = _parse_structured_date(date_str)

                if not date_text:
                    # Search the surrounding page text for a date if schema omitted it.
                    description = item.get("description", "")
                    haystack = " ".join(part for part in [description, source_url] if part)
                    for pattern in [
                        r"(\d{1,2}\s+[a-z]{3,9}\s+20\d{2})",
                        r"([a-z]{3,9}\s+\d{1,2},?\s+20\d{2})",
                    ]:
                        match = re.search(pattern, haystack, re.IGNORECASE)
                        if match:
                            date_text = _format_date(match.group(1))
                            break

                    if not date_text:
                        page_text = soup.get_text(" ", strip=True)
                        date_match = re.search(r"(\d{1,2}\s+[a-z]{3,9}\s+20\d{2})", page_text, re.IGNORECASE)
                        if date_match:
                            date_text = _format_date(date_match.group(1))
                            time_text = _extract_time_from_text(page_text)

                event = {
                    "venue": venue_name,
                    "title": title,
                    "date": date_text,
                    "time": time_text,
                    "link": event_url,
                    "image_url": image_url,
                    "source_url": source_url,
                    "extraction_method": "jsonld",
                    "title_source": "jsonld",
                    "date_source": "jsonld" if date_text else "",
                    "time_source": "jsonld" if time_text else "",
                    "confidence_reasons": [
                        "structured_event_data",
                        "venue_match",
                        *(["event_specific_link"] if event_url and _is_event_link(event_url) else []),
                    ],
                }
                events.append(event)

        except json.JSONDecodeError as e:
            LOGGER.debug(f"Failed to parse JSON-LD: {e}")
            continue
        except Exception as e:
            LOGGER.debug(f"Error extracting structured event: {e}")
            continue

    return events


def _extract_pagination_links(html: str, base_url: str) -> list[str]:
    """Extract next page URLs from pagination elements.
    
    Looks for:
    - Links with rel="next"
    - Button/link elements with data-page or data-url attributes
    - Common pagination patterns (Next, pagination buttons, etc.)
    
    Args:
        html: HTML content
        base_url: Base URL for resolving relative links
    
    Returns:
        List of pagination URLs
    """
    soup = BeautifulSoup(html, "html.parser")
    links = []

    # Look for rel="next" links
    next_link = soup.find("a", rel="next")
    if next_link and next_link.get("href"):
        links.append(_absolute_url(next_link["href"], base_url))

    # Look for data-url attributes (common pagination pattern)
    for elem in soup.find_all(["button", "a", "li"]):
        data_url = elem.get("data-url")
        if data_url:
            links.append(_absolute_url(data_url, base_url))
            continue

        # Check for data-page pattern
        if elem.get("data-page"):
            # Construct URL from current base
            parsed = urlparse(base_url)
            if "?" in base_url:
                base_for_page = base_url.rsplit("&", 1)[0]
            else:
                base_for_page = base_url
            page_url = f"{base_for_page}?page={elem['data-page']}"
            links.append(page_url)

    # Limit to 2 pagination URLs
    return links[:2]


def _generate_pagination_candidates(base_url: str) -> list[str]:
    """Generate common pagination URL candidates for a given base URL.
    
    Generates variants like:
    - /events?page=2
    - /events/page/2
    
    Limits to 2 pages maximum.
    
    Args:
        base_url: Base URL to generate pagination candidates from
    
    Returns:
        List of candidate URLs
    """
    candidates = []

    parsed = urlparse(base_url)
    path = parsed.path.rstrip("/")

    # Try common pagination patterns
    for page_num in [2]:
        # Pattern: /events?page=2
        if "?" in base_url:
            url = f"{base_url}&page={page_num}"
        else:
            url = f"{base_url}?page={page_num}"
        candidates.append(url)

        # Pattern: /events/page/2
        url = f"{path}/page/{page_num}"
        if parsed.netloc:
            url = f"{parsed.scheme}://{parsed.netloc}{url}"
        candidates.append(url)

    return candidates[:2]


def resolve_candidate_urls(venue_name: str, source_url: str) -> list[str]:
    """Resolve candidate URLs for a venue.
    
    Returns multiple candidate URLs to try:
    1. The primary source URL
    2. Fallback URLs from venue_config
    3. Common path variants (/events, /whats-on, etc.)
    
    Args:
        venue_name: Name of the venue
        source_url: Primary source URL
    
    Returns:
        List of candidate URLs, prioritized
    """
    candidates: list[str] = []

    def add_candidate(url: str) -> None:
        if url and url not in candidates:
            candidates.append(url)

    add_candidate(source_url)

    # Add fallback URLs from config
    fallback_urls = get_fallback_urls(venue_name)
    for fallback_url in fallback_urls:
        add_candidate(fallback_url)

    # Try common event path variants
    parsed = urlparse(source_url)
    base_url = f"{parsed.scheme}://{parsed.netloc}"

    common_paths = ["/events", "/whats-on", "/events/", "/en/events", "/en/whats-on"]
    for path in common_paths:
        variant = base_url + path
        add_candidate(variant)

    return candidates


def extract_event_details_from_html(
    html: str,
    venue_name: str,
    source_url: str,
    diagnostics: dict[str, int] | None = None,
) -> list[dict[str, Any]]:
    """Extract event details from HTML content.
    
    Uses a multi-stage approach:
    1. Extract structured data (JSON-LD)
    2. Apply venue-specific selectors
    3. If no events found, extract from plain links
    4. Filter junk events
    5. Normalize and deduplicate
    
    Args:
        html: HTML content to parse
        venue_name: Venue name for event metadata
        source_url: Source URL
        diagnostics: Dictionary to track extraction metrics
    
    Returns:
        List of event dictionaries
    """
    if diagnostics is None:
        diagnostics = {
            "html_candidates": 0,
            "structured_candidates": 0,
            "rejected": 0,
            "deduped": 0,
            "fetch_errors": 0,
        }

    soup = BeautifulSoup(html, "html.parser")
    events = []

    # Stage 1: Extract structured data
    structured = _extract_structured_events(soup, venue_name, source_url)
    events.extend(structured)
    diagnostics["structured_candidates"] = len(structured)

    # Detail pages often expose the authoritative schedule in a hero header
    # instead of JSON-LD or an event-card selector.
    if _is_event_link(source_url):
        page_text = soup.get_text(" ", strip=True)
        detail_date_match = re.search(
            r"(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\w*\s+\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]{3,12}\s+20\d{2}",
            page_text,
            re.IGNORECASE,
        )
        if detail_date_match:
            title_element = soup.find("h1") or soup.find("title")
            detail_title = title_element.get_text(" ", strip=True) if title_element else ""
            detail_title = re.sub(r"\s*[|\-].*$", "", detail_title).strip()
            detail_date = _format_date(detail_date_match.group(0))
            detail_context = page_text[detail_date_match.start() : detail_date_match.end() + 80]
            detail_time = _extract_time_from_text(detail_context)
            if detail_title and not _is_navigation_candidate(detail_title, source_url, detail_date):
                events.append(
                    {
                        "venue": venue_name,
                        "title": detail_title,
                        "date": detail_date,
                        "time": detail_time,
                        "link": source_url,
                        "image_url": "",
                        "source_url": source_url,
                        "extraction_method": "detail_header",
                        "title_source": "detail_header",
                        "date_source": "detail_header",
                        "time_source": "detail_header" if detail_time else "",
                        "confidence_reasons": ["detail_page_fetched", "valid_date", "venue_match"],
                    }
                )

    # Stage 2: Apply venue-specific selectors
    # Check if this venue has specific (non-generic) selectors
    normalized_venue = _normalize_name(venue_name)
    has_venue_specific_selectors = normalized_venue in VENUE_SELECTORS
    selectors = get_selectors_for_venue(venue_name)
    events_before_selectors = len(events)
    seen_elements: set[int] = set()

    for selector in selectors:
        try:
            elements = soup.select(selector)
            for elem in elements:
                element_id = id(elem)
                if element_id in seen_elements:
                    continue
                seen_elements.add(element_id)
                # Try to extract title - prefer heading tags over other elements
                title = ""
                title_elem = None
                
                # First try headings (h2, h3, h4)
                for tag in ["h2", "h3", "h4"]:
                    heading = elem.find(tag)
                    if heading:
                        title_elem = heading
                        break

                if not title_elem:
                    title_elem = elem.find(class_=re.compile(r"event[-_]?name|event[-_]?title", re.I))
                    if title_elem:
                        title_elem = title_elem.find(["h2", "h3", "h4", "p"]) or title_elem
                
                # If no heading, try links and spans
                if not title_elem:
                    title_elem = elem.find(["a", "span"])
                
                if not title_elem:
                    continue

                title = title_elem.get_text(strip=True)
                if not title:
                    continue

                # Prefer the actual event title instead of ticket/CTA text in the same container.
                if title.lower().startswith(("buy ", "get tickets", "more info", "learn more")):
                    for candidate in elem.find_all("a", href=True):
                        candidate_text = candidate.get_text(strip=True)
                        if candidate_text and not _looks_like_silly_title(candidate_text):
                            title = candidate_text
                            break

                # Normalize "Buy Tickets for X" -> "X" BEFORE junk check
                if "buy ticket" in title.lower() and " for " in title.lower():
                    title = re.sub(r"^buy tickets? for\s+", "", title, flags=re.IGNORECASE).strip()

                if not title or _looks_like_silly_title(title):
                    continue

                # Try to extract URL
                link_elem = elem.find("a")
                link = ""
                if link_elem and link_elem.get("href"):
                    link = _absolute_url(link_elem["href"], source_url)
                for candidate in elem.find_all("a", href=True):
                    candidate_text = candidate.get_text(strip=True)
                    if candidate_text and not _looks_like_silly_title(candidate_text):
                        link = _absolute_url(candidate["href"], source_url)
                        break

                # Try to extract date
                date_text = ""
                date_elem = elem.find(["time", "span", "div"], class_=re.compile(r"date|day|month|year|time", re.I))
                if date_elem:
                    date_attr = date_elem.get("datetime") or date_elem.get_text(" ", strip=True)
                    date_text = _format_date(date_attr) if date_attr else ""

                if not date_text:
                    for candidate in elem.find_all(["h1", "h2", "h3", "h4", "h5", "h6", "time", "span", "div", "p"]):
                        candidate_text = candidate.get_text(" ", strip=True)
                        if re.search(r"(?:[A-Za-z]{3,9}\s+)?\d{1,2}\s+[A-Za-z]{3,9}\s+20\d{2}", candidate_text) or re.search(r"[A-Za-z]{3,9}\s+\d{1,2},?\s+20\d{2}", candidate_text):
                            date_text = _format_date(candidate_text)
                            break

                if _is_navigation_candidate(title, link, date_text):
                    diagnostics["rejected"] = diagnostics.get("rejected", 0) + 1
                    continue

                time_text = ""
                time_elem = elem.find(class_=re.compile(r"time|start|end", re.I))
                if time_elem:
                    time_text = _extract_time_from_text(time_elem.get_text(" ", strip=True))
                if not time_text:
                    full_text = elem.get_text(" ", strip=True)
                    time_text = _extract_time_from_text(full_text)

                # Try to extract image
                image_url = ""
                img_elem = elem.find("img")
                if img_elem and img_elem.get("src"):
                    image_url = _absolute_url(img_elem["src"], source_url)

                if title and not _looks_like_silly_title(title):
                    event = {
                        "venue": venue_name,
                        "title": title,
                        "date": date_text,
                        "time": time_text,
                        "link": link,
                        "image_url": image_url,
                        "source_url": source_url,
                        "extraction_method": "venue_selector",
                        "title_source": "venue_selector",
                        "date_source": "venue_selector" if date_text else "",
                        "time_source": "venue_selector" if time_text else "",
                    }
                    events.append(event)

        except Exception as e:
            LOGGER.debug(f"Error extracting with selector {selector}: {e}")
            continue

    # Check if we found any events with selectors
    found_with_selectors = len(events) > events_before_selectors

    # Stage 3: Only do generic link extraction if we found NO events with selectors
    # AND there are no venue-specific selectors (meaning this is not a venue with targeted markup)
    if not found_with_selectors and not has_venue_specific_selectors:
        # Only extract from plain links if this venue has no specific selectors and we found nothing
        try:
            for link_elem in soup.find_all("a"):
                title_elem = link_elem.find(class_=re.compile(r"(?:events?|listing)[-_]+title", re.I))
                if title_elem:
                    title = title_elem.get_text(" ", strip=True)
                    for extra_info in title_elem.select(".events__extra-info"):
                        title = title.replace(extra_info.get_text(" ", strip=True), "").strip()
                else:
                    title = link_elem.get_text(strip=True)
                href = link_elem.get("href", "")
                
                if not title or not href or _looks_like_silly_title(title):
                    continue
                
                # Look for date text nearby (in parent or siblings)
                date_text = ""
                parent = link_elem.parent
                if parent:
                    # Check siblings for date text
                    date_nodes = [parent]
                    ancestor = parent.parent
                    for _ in range(2):
                        if ancestor:
                            date_nodes.append(ancestor)
                            ancestor = ancestor.parent
                    for node in date_nodes:
                        text = node.get_text(" ", strip=True)
                        if any(month in text.lower() for month in MONTH_PATTERNS.keys()) or re.search(r"\d{1,2}\s+\d{1,2}", text):
                            date_text = _format_date(text)
                            if date_text:
                                break

                link = _absolute_url(href, source_url)
                if not date_text and not _is_event_link(link):
                    diagnostics["rejected"] = diagnostics.get("rejected", 0) + 1
                    continue
                if _is_navigation_candidate(title, link, date_text):
                    diagnostics["rejected"] = diagnostics.get("rejected", 0) + 1
                    continue
                
                if title and not any(e.get("title") == title and e.get("link") == link for e in events):
                    event = {
                        "venue": venue_name,
                        "title": title,
                        "date": date_text,
                        "time": "",
                        "link": link,
                        "image_url": "",
                        "source_url": source_url,
                        "extraction_method": "generic_link",
                        "title_source": "listing_link",
                        "date_source": "listing_context" if date_text else "",
                    }
                    events.append(event)
        except Exception as e:
            LOGGER.debug(f"Error extracting from plain links: {e}")

    diagnostics["html_candidates"] = len(events) - diagnostics["structured_candidates"]

    # Filter junk events
    before_filter = len(events)
    events = [e for e in events if not _is_junk_event(e)]
    diagnostics["rejected"] = before_filter - len(events)

    # Deduplicate
    seen: set[str] = set()
    deduped = []
    for event in events:
        norm_title = _normalize_title(event.get("title", ""))
        norm_date = event.get("date", "")
        norm_time = str(event.get("time") or "")
        key = f"{norm_title}|{norm_date}|{norm_time}"

        if key not in seen:
            deduped.append(event)
            seen.add(key)

    diagnostics["deduped"] = len(events) - len(deduped)

    return deduped


def _postprocess_events(
    events: list[dict[str, Any]],
    venue_name: str,
    source_url: str,
    diagnostics: dict[str, int] | None = None,
) -> list[dict[str, Any]]:
    """Clean and normalize extracted events.
    
    - Validates date formats
    - Normalizes titles and URLs
    - Deduplicates
    - Assigns event IDs
    
    Args:
        events: Raw events from extraction
        venue_name: Venue name
        source_url: Source URL
        diagnostics: Extraction diagnostics
    
    Returns:
        Normalized events
    """
    if diagnostics is None:
        diagnostics = {
            "html_candidates": 0,
            "structured_candidates": 0,
            "rejected": 0,
            "deduped": 0,
            "fetch_errors": 0,
        }

    processed = []
    seen_keys = set()

    for event in events:
        # Normalize title
        title = event.get("title", "").strip()
        if not title:
            continue

        link = str(event.get("link") or "")
        event_date = str(event.get("date") or "")
        if _is_navigation_candidate(title, link, event_date):
            diagnostics["rejected"] = diagnostics.get("rejected", 0) + 1
            continue
        if event_date:
            try:
                datetime.strptime(event_date, "%Y-%m-%d")
            except ValueError:
                diagnostics["rejected"] = diagnostics.get("rejected", 0) + 1
                continue
        if not event_date and not _is_event_link(link):
            diagnostics["rejected"] = diagnostics.get("rejected", 0) + 1
            continue

        # Create normalized key for deduplication
        norm_title = _normalize_title(title)
        norm_date = event.get("date", "")
        norm_time = str(event.get("time") or "")
        key = f"{norm_title}|{norm_date}|{norm_time}"

        if key in seen_keys:
            diagnostics["deduped"] = diagnostics.get("deduped", 0) + 1
            continue

        seen_keys.add(key)

        # Ensure required fields
        event["venue"] = event.get("venue") or venue_name
        event["source_url"] = event.get("source_url") or source_url
        reasons = set(event.get("confidence_reasons") or [])
        if event.get("link") and _is_event_link(str(event["link"])):
            reasons.add("event_specific_link")
        if event_date:
            reasons.add("valid_date")
        if norm_time:
            reasons.add("valid_time")
        if event.get("venue") == venue_name:
            reasons.add("venue_match")
        event["confidence_reasons"] = sorted(reasons)
        apply_confidence(event)

        # Assign event ID if not present
        if "event_id" not in event:
            id_source = (
                f"{_normalize_title(event.get('venue') or venue_name)}|"
                f"{event.get('source_url') or source_url}|"
                f"{norm_title}|{norm_date}|{norm_time}|{event.get('link', '')}"
            )
            event["event_id"] = hashlib.md5(id_source.encode()).hexdigest()[:16]

        processed.append(event)

    return processed


def _enrich_events_from_detail_pages(
    events: list[dict[str, Any]],
    venue_name: str,
    source_url: str,
    timeout: int,
    session: requests.Session | None,
    diagnostics: dict[str, int],
) -> list[dict[str, Any]]:
    """Fill missing event fields from identified event detail pages."""
    enriched = []
    for event in events:
        if event.get("date") and event.get("time"):
            enriched.append(event)
            continue

        detail_url = str(event.get("link") or "")
        if not _is_event_link(detail_url):
            enriched.append(event)
            continue

        try:
            cached_page = get_cached_page(detail_url, SETTINGS.output_dir, parser_version=PAGE_CACHE_PARSER_VERSION)
            if cached_page:
                detail_html = str(cached_page["html"])
                diagnostics["detail_cache_hits"] = diagnostics.get("detail_cache_hits", 0) + 1
            else:
                detail_html = fetch_page(detail_url, timeout=timeout, session=session, venue_name=venue_name)
                save_cached_page(detail_url, detail_html, SETTINGS.output_dir, parser_version=PAGE_CACHE_PARSER_VERSION)
                diagnostics["detail_cache_writes"] = diagnostics.get("detail_cache_writes", 0) + 1
            detail_events = extract_event_details_from_html(
                detail_html,
                venue_name,
                detail_url,
                diagnostics={
                    "html_candidates": 0,
                    "structured_candidates": 0,
                    "rejected": 0,
                    "deduped": 0,
                    "fetch_errors": 0,
                },
            )
            matching = next(
                (
                    detail_event
                    for detail_event in detail_events
                    if detail_event.get("date") or detail_event.get("time")
                ),
                None,
            )
            if matching:
                event["date"] = event.get("date") or matching.get("date", "")
                event["time"] = event.get("time") or matching.get("time", "")
                event["image_url"] = event.get("image_url") or matching.get("image_url", "")
                reasons = set(event.get("confidence_reasons") or [])
                reasons.update({"detail_page_fetched", "title_match", "venue_match"})
                if event.get("date"):
                    event["date_source"] = event.get("date_source") or "detail_page"
                    reasons.add("valid_date")
                if event.get("time"):
                    event["time_source"] = event.get("time_source") or "detail_page"
                    reasons.add("valid_time")
                event["detail_page_fetched"] = True
                event["confidence_reasons"] = sorted(reasons)
                diagnostics["detail_pages_enriched"] = diagnostics.get("detail_pages_enriched", 0) + 1
        except Exception as exc:
            diagnostics["detail_fetch_errors"] = diagnostics.get("detail_fetch_errors", 0) + 1
            LOGGER.debug("Detail-page enrichment failed for %s: %s", detail_url, exc)
        enriched.append(event)
    return enriched


def scrape_venue_events(
    venue_row: dict[str, Any],
    timeout: int = 20,
    session: requests.Session | None = None,
) -> dict[str, Any]:
    """Scrape events from a single venue.

    Args:
        venue_row: Dictionary with 'venue' and 'url' keys
        timeout: Request timeout in seconds
        session: Requests session for connection pooling

    Returns:
        Dictionary with venue, events, and diagnostics
    """
    venue_name = venue_row.get("venue", "")
    source_url = venue_row.get("url", "")

    result = {
        "venue": venue_name,
        "source_url": source_url,
        "events": [],
        "diagnostics": {
            "html_candidates": 0,
            "structured_candidates": 0,
            "rejected": 0,
            "deduped": 0,
            "fetch_errors": 0,
            "plugin": "generic",
            "candidate_count": 0,
            "candidates_attempted": 0,
            "selected_candidate": "",
        },
    }

    if not venue_name or not source_url:
        return result

    try:
        from scraper.registry import get_scraper_for_venue

        scraper = get_scraper_for_venue(venue_name, source_url)
    except Exception:
        scraper = None

    # The generic fallback is intentionally handled by the resolver and fetch helpers below.
    # Treating it as a plugin would bypass the project-level patch points used by compatibility tests.
    if scraper is not None and getattr(scraper.__class__, "__name__", "") == "GenericVenueScraper":
        scraper = None

    result["diagnostics"]["plugin"] = scraper.__class__.__name__ if scraper is not None else "generic"

    candidates = scraper.candidate_urls() if scraper is not None else resolve_candidate_urls(venue_name, source_url)
    if not candidates:
        return result
    result["diagnostics"]["candidate_count"] = len(candidates)

    session_obj = VenueScrapeSession(venue_name, source_url, candidate_urls=[candidates[0]])

    while session_obj.pending_urls and len(session_obj.scraped_urls) < _MAX_PAGINATION_PAGES:
        url = session_obj.pending_urls.pop(0)
        session_obj.mark_scraped(url)

        if not _is_fetchable_url(url):
            continue

        try:
            result["diagnostics"]["candidates_attempted"] += 1
            if scraper is not None:
                html = scraper.fetch_page(url, timeout=timeout, session=session)
            else:
                html = fetch_page(url, timeout=timeout, session=session)
            result["diagnostics"]["selected_candidate"] = url

            if scraper is not None:
                events = scraper.parse_events(html, url, diagnostics=result["diagnostics"])
            else:
                events = extract_event_details_from_html(html, venue_name, url, diagnostics=result["diagnostics"])

            if events:
                session_obj.add_events(events)

            if url != session_obj.primary_url:
                result["diagnostics"]["pagination_pages"] = result["diagnostics"].get("pagination_pages", 0) + 1
            for page_url in _extract_pagination_links(html, url):
                session_obj.enqueue(page_url)

        except Exception as e:
            result["diagnostics"]["fetch_errors"] += 1
            LOGGER.debug(f"Error scraping {url}: {e}")
            continue

    if session_obj.pending_urls:
        result["diagnostics"]["pagination_limit_reached"] = 1

    enriched_events = _enrich_events_from_detail_pages(
        session_obj.events,
        venue_name,
        source_url,
        timeout,
        session,
        result["diagnostics"],
    )
    result["events"] = _postprocess_events(enriched_events, venue_name, source_url, result["diagnostics"])

    return result


async def _enrich_events_from_detail_pages_async(
    events: list[dict[str, Any]],
    venue_name: str,
    source_url: str,
    timeout: int,
    session: aiohttp.ClientSession,
    diagnostics: dict[str, int],
) -> list[dict[str, Any]]:
    """Fill missing detail-page metadata for a batch of events."""
    enriched_events = []
    for event in events:
        if event.get("date") and event.get("time"):
            enriched_events.append(event)
            continue
        detail_url = str(event.get("link") or "")
        if not _is_event_link(detail_url):
            enriched_events.append(event)
            continue
        try:
            cached_page = get_cached_page(detail_url, SETTINGS.output_dir, parser_version=PAGE_CACHE_PARSER_VERSION)
            if cached_page:
                detail_html = str(cached_page["html"])
                diagnostics["detail_cache_hits"] = diagnostics.get("detail_cache_hits", 0) + 1
            else:
                detail_html = await async_fetch_page(
                    detail_url,
                    timeout=timeout,
                    session=session,
                    venue_name=venue_name,
                )
                save_cached_page(detail_url, detail_html, SETTINGS.output_dir, parser_version=PAGE_CACHE_PARSER_VERSION)
                diagnostics["detail_cache_writes"] = diagnostics.get("detail_cache_writes", 0) + 1
            detail_events = extract_event_details_from_html(
                detail_html,
                venue_name,
                detail_url,
                diagnostics={
                    "html_candidates": 0,
                    "structured_candidates": 0,
                    "rejected": 0,
                    "deduped": 0,
                    "fetch_errors": 0,
                },
            )
            matching = next(
                (detail_event for detail_event in detail_events if detail_event.get("date") or detail_event.get("time")),
                None,
            )
            if matching:
                event["date"] = event.get("date") or matching.get("date", "")
                event["time"] = event.get("time") or matching.get("time", "")
                event["image_url"] = event.get("image_url") or matching.get("image_url", "")
                reasons = set(event.get("confidence_reasons") or [])
                reasons.update({"detail_page_fetched", "title_match", "venue_match"})
                if event.get("date"):
                    event["date_source"] = event.get("date_source") or "detail_page"
                    reasons.add("valid_date")
                if event.get("time"):
                    event["time_source"] = event.get("time_source") or "detail_page"
                    reasons.add("valid_time")
                event["detail_page_fetched"] = True
                event["confidence_reasons"] = sorted(reasons)
                diagnostics["detail_pages_enriched"] = diagnostics.get("detail_pages_enriched", 0) + 1
        except Exception as exc:
            diagnostics["detail_fetch_errors"] = diagnostics.get("detail_fetch_errors", 0) + 1
            LOGGER.debug("Async detail-page enrichment failed for %s: %s", detail_url, exc)
        enriched_events.append(event)
    return enriched_events


async def async_scrape_venue_events(
    venue_row: dict[str, Any],
    session: aiohttp.ClientSession,
    semaphore: asyncio.Semaphore,
    timeout: int = 20,
) -> dict[str, Any]:
    """Asynchronously scrape events from a single venue."""
    async with semaphore:
        try:
            venue_name = venue_row.get("venue", "")
            source_url = venue_row.get("url", "")

            result = {
                "venue": venue_name,
                "source_url": source_url,
                "events": [],
                "diagnostics": {
                    "html_candidates": 0,
                    "structured_candidates": 0,
                    "rejected": 0,
                    "deduped": 0,
                    "fetch_errors": 0,
                    "plugin": "generic",
                    "candidate_count": 0,
                    "candidates_attempted": 0,
                    "selected_candidate": "",
                },
            }

            if not venue_name or not source_url:
                return result

            try:
                from scraper.registry import get_scraper_for_venue

                scraper = get_scraper_for_venue(venue_name, source_url)
            except Exception:
                scraper = None

            if scraper is not None and getattr(scraper.__class__, "__name__", "") == "GenericVenueScraper":
                scraper = None

            result["diagnostics"]["plugin"] = scraper.__class__.__name__ if scraper is not None else "generic"

            candidates = scraper.candidate_urls() if scraper is not None else resolve_candidate_urls(venue_name, source_url)
            if not candidates:
                return result
            result["diagnostics"]["candidate_count"] = len(candidates)

            url = candidates[0]
            events: list[dict[str, Any]] = []
            selected_html = ""

            try:
                for candidate_url in candidates:
                    try:
                        result["diagnostics"]["candidates_attempted"] += 1
                        if scraper is not None:
                            html = await scraper.fetch_page_async(candidate_url, timeout=timeout, session=session)
                            events = scraper.parse_events(html, candidate_url, diagnostics=result["diagnostics"])
                        else:
                            html = await async_fetch_page(candidate_url, timeout=timeout, session=session)
                            events = extract_event_details_from_html(html, venue_name, candidate_url, diagnostics=result["diagnostics"])

                        if events:
                            url = candidate_url
                            selected_html = html
                            result["diagnostics"]["selected_candidate"] = candidate_url
                            break
                    except Exception as e:
                        result["diagnostics"]["fetch_errors"] += 1
                        LOGGER.debug(f"Error async scraping {candidate_url}: {e}")
                        continue

                pending_urls = _extract_pagination_links(selected_html, url) if selected_html else []
                scraped_urls = {url} if selected_html else set()
                collected_events = list(events)
                while pending_urls and len(scraped_urls) < _MAX_PAGINATION_PAGES:
                    page_url = pending_urls.pop(0)
                    if page_url in scraped_urls:
                        continue
                    scraped_urls.add(page_url)
                    try:
                        if scraper is not None:
                            page_html = await scraper.fetch_page_async(page_url, timeout=timeout, session=session)
                            page_events = scraper.parse_events(page_html, page_url, diagnostics=result["diagnostics"])
                        else:
                            page_html = await async_fetch_page(page_url, timeout=timeout, session=session)
                            page_events = extract_event_details_from_html(
                                page_html, venue_name, page_url, diagnostics=result["diagnostics"]
                            )
                        collected_events.extend(page_events)
                        result["diagnostics"]["pagination_pages"] = result["diagnostics"].get("pagination_pages", 0) + 1
                        for next_page in _extract_pagination_links(page_html, page_url):
                            if next_page not in scraped_urls and next_page not in pending_urls:
                                pending_urls.append(next_page)
                    except Exception as e:
                        result["diagnostics"]["fetch_errors"] += 1
                        LOGGER.debug("Error scraping pagination URL %s: %s", page_url, e)

                if pending_urls:
                    result["diagnostics"]["pagination_limit_reached"] = 1

                result["events"] = _postprocess_events(
                    await _enrich_events_from_detail_pages_async(
                        collected_events,
                        venue_name,
                        source_url,
                        timeout,
                        session,
                        result["diagnostics"],
                    ),
                    venue_name,
                    source_url,
                    result["diagnostics"],
                )

            except Exception as e:
                result["diagnostics"]["fetch_errors"] += 1
                LOGGER.debug(f"Error async scraping {url}: {e}")

            return result

        except Exception as e:
            LOGGER.error(f"Async scrape error: {e}")
            raise


def scrape_all_venues(
    csv_path: str,
    timeout: int = 20,
    venue_name_filter: str | None = None,
) -> list[dict[str, Any]]:
    """Scrape all venues from a CSV file (synchronous)."""
    started_at = time.monotonic()
    catalog = load_venue_catalog(csv_path, venue_name_filter=venue_name_filter)

    results = []

    venues_succeeded = 0
    fetch_errors = 0
    with requests.Session() as session:
        for row in catalog:
            try:
                result = scrape_venue_events(row, timeout=timeout, session=session)
                if result["diagnostics"].get("fetch_errors", 0) == 0:
                    venues_succeeded += 1
                fetch_errors += result["diagnostics"].get("fetch_errors", 0)
                results.append(result)
            except Exception as e:
                fetch_errors += 1
                LOGGER.error(f"Error scraping {row.get('venue')}: {e}")

    _LAST_SCRAPE_SUMMARY.update(
        {
            "duration_seconds": round(time.monotonic() - started_at, 3),
            "venues_attempted": len(catalog),
            "venues_succeeded": venues_succeeded,
            "fetch_errors": fetch_errors,
            "venue_diagnostics": _build_venue_diagnostics(results),
            "updated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        }
    )

    return results


async def async_scrape_all_venues(
    csv_path: str,
    timeout: int = 20,
    concurrency: int = 5,
    venue_name_filter: str | None = None,
) -> list[dict[str, Any]]:
    """Asynchronously scrape all venues (async)."""
    if timeout <= 0:
        raise ValueError("timeout must be a positive integer")
    if concurrency <= 0:
        raise ValueError("concurrency must be a positive integer")

    started_at = time.monotonic()
    catalog = load_venue_catalog(csv_path, venue_name_filter=venue_name_filter)

    semaphore = asyncio.Semaphore(concurrency)
    tasks = []

    async with aiohttp.ClientSession() as session:
        for row in catalog:
            task = async_scrape_venue_events(row, session, semaphore, timeout=timeout)
            tasks.append(task)

        results = []
        venues_succeeded = 0
        fetch_errors = 0
        for coro in asyncio.as_completed(tasks):
            try:
                result = await coro
                results.append(result)
                if result["diagnostics"].get("fetch_errors", 0) == 0:
                    venues_succeeded += 1
                fetch_errors += result["diagnostics"].get("fetch_errors", 0)
            except Exception as e:
                fetch_errors += 1
                LOGGER.error(f"Error in async scrape: {e}")

        _LAST_SCRAPE_SUMMARY.update(
            {
                "duration_seconds": round(time.monotonic() - started_at, 3),
                "venues_attempted": len(catalog),
                "venues_succeeded": venues_succeeded,
                "fetch_errors": fetch_errors,
                "venue_diagnostics": _build_venue_diagnostics(results),
                "updated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            }
        )

        return results

def _retry_failed_venues(
    csv_path: str,
    results: list[dict[str, Any]],
    timeout: int,
    venue_name_filter: str | None = None,
) -> list[dict[str, Any]]:
    catalog = load_venue_catalog(csv_path, venue_name_filter=venue_name_filter)
    if not catalog:
        return scrape_all_venues(csv_path, timeout=timeout, venue_name_filter=venue_name_filter)
    results_by_venue = {result.get("venue"): result for result in results}
    failed_names = {
        venue_name
        for venue_name, result in results_by_venue.items()
        if result.get("diagnostics", {}).get("fetch_errors", 0)
    }
    failed_names.update(row["venue"] for row in catalog if row["venue"] not in results_by_venue)
    if not failed_names:
        return results

    with requests.Session() as session:
        for row in catalog:
            if row["venue"] in failed_names:
                results_by_venue[row["venue"]] = scrape_venue_events(row, timeout=timeout, session=session)
    return [results_by_venue[row["venue"]] for row in catalog if row["venue"] in results_by_venue]


def load_venue_catalog(
    csv_path: str,
    venue_name_filter: str | None = None,
) -> list[dict[str, Any]]:
    """Load venue catalog from CSV file.
    
    Expected CSV columns: venue, url (or "event list site")
    
    Args:
        csv_path: Path to venue CSV
        venue_name_filter: Optional venue name to filter by (case-insensitive)
    
    Returns:
        List of venue rows
    """
    rows = []

    if not Path(csv_path).exists():
        LOGGER.warning(f"Venue catalog not found: {csv_path}")
        return rows

    try:
        with open(csv_path, "r", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            for row in reader:
                if not row:
                    continue

                # Handle different column names
                venue_name = row.get("venue") or row.get("Venue") or ""
                url = row.get("url") or row.get("event list site") or row.get("URL") or ""

                if not venue_name or not url:
                    continue

                # Apply filter if provided
                if venue_name_filter:
                    if venue_name_filter.lower() not in venue_name.lower():
                        continue

                rows.append({
                    "venue": venue_name.strip(),
                    "url": url.strip(),
                })

    except Exception as e:
        LOGGER.error(f"Error loading venue catalog: {e}")

    return rows


def _deterministic_low_confidence_review(
    events: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Apply deterministic review boost for low-confidence event-like links.
    
    If an event has a low score but contains event-like elements
    (specific event URL pattern, etc.), boost the score for review.
    
    Args:
        events: Events with scores
    
    Returns:
        Events with potentially adjusted scores/review_status
    """
    reviewed = []

    for event in events:
        score = normalize_confidence(event.get("score") or event.get("confidence_score") or 0)
        link = event.get("link", "").lower()

        # Boost score if link looks event-specific
        if score < 0.40 and any(pattern in link for pattern in ["/event", "/show", "/concert", "/detail"]):
            event["score"] = max(score, 0.35)
            event["confidence_score"] = max(normalize_confidence(event.get("confidence_score") or 0), 0.35)

        reviewed.append(event)

    return reviewed


def build_calendar_payload(
    events: list[dict[str, Any]],
    output_dir: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Build final calendar payload with review queue integration.
    
    - Adds event IDs
    - Integrates with review queue
    - Sets initial review status
    - Structures for output
    
    Args:
        events: Extracted events
        output_dir: Output directory for review queue
    
    Returns:
        Events ready for output
    """
    if output_dir is None:
        output_dir = SETTINGS.output_dir

    payload = []
    events = _deterministic_low_confidence_review(events)

    # Load existing review queue if available
    existing_queue = {}
    if load_review_queue:
        try:
            queue = load_review_queue(output_dir=output_dir)
            existing_queue = {item["event_id"]: item for item in queue.get("review_items", [])}
        except Exception:
            pass

    for event in events:
        # Ensure event ID
        if "event_id" not in event:
            id_source = f"{_normalize_title(event.get('title', ''))}|{event.get('date', '')}|{event.get('time', '')}|{event.get('link', '')}"
            event["event_id"] = hashlib.md5(id_source.encode()).hexdigest()[:16]

        # Preserve existing review status or set default
        if event["event_id"] in existing_queue:
            review_item = existing_queue[event["event_id"]]
            event["review_status"] = review_item.get("review_status", "pending")
            event["confidence_score"] = normalize_confidence(review_item.get("confidence_score", 0.5))
            event["reviewer"] = review_item.get("reviewer")
            event["reviewed_at"] = review_item.get("reviewed_at")
            event["review_notes"] = review_item.get("review_notes")
            event["original_data"] = review_item.get("original_data", {})
            event["final_data"] = review_item.get("final_data", {})
            event["change_log"] = review_item.get("change_log", [])
        else:
            # Set initial review status based on confidence
            event["confidence_score"] = normalize_confidence(event.get("confidence_score", 0.5))
            score = event["confidence_score"]
            if score >= SETTINGS.review_auto_approve_score_min:
                event["review_status"] = "approved"
            elif score < SETTINGS.review_pending_score_min:
                event["review_status"] = "rejected"
            else:
                event["review_status"] = "pending"

            event.setdefault("reviewer", None)
            event.setdefault("reviewed_at", None)
            event.setdefault("review_notes", None)
            event.setdefault("original_data", {})
            event.setdefault("final_data", {})
            event.setdefault("change_log", [])

        payload.append(event)

    return payload


def generate_ics_calendar(events: list[dict[str, Any]]) -> str:
    """Generate ICS calendar format from events.
    
    Args:
        events: List of events
    
    Returns:
        ICS format string
    """
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Venue Data Scraper//EN",
        "CALSCALE:GREGORIAN",
    ]

    for event in events:
        # Skip events without dates
        date_str = event.get("date", "").strip()
        if not date_str:
            continue

        # Only include approved events
        if event.get("review_status") not in ["approved", None]:
            continue

        lines.append("BEGIN:VEVENT")

        # Date
        try:
            event_date = datetime.strptime(date_str, "%Y-%m-%d")
            lines.append(f"DTSTART;VALUE=DATE:{event_date.strftime('%Y%m%d')}")
        except ValueError:
            continue

        # Title
        title = event.get("title", "").replace("\n", " ").replace("\\", "\\\\").replace(",", "\\,")
        lines.append(f"SUMMARY:{title}")

        # Venue
        venue = event.get("venue", "").replace("\n", " ").replace("\\", "\\\\").replace(",", "\\,")
        if venue:
            lines.append(f"LOCATION:{venue}")

        # Description
        description = f"Source: {event.get('source_url', '')}"
        if event.get("link"):
            description += f"\nEvent: {event.get('link', '')}"
        description = description.replace("\n", "\\n").replace("\\", "\\\\").replace(",", "\\,")
        lines.append(f"DESCRIPTION:{description}")

        # Unique ID
        lines.append(f"UID:{event.get('event_id', 'unknown')}@venuescraper")

        # Timestamp
        lines.append(f"DTSTAMP:{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}")

        lines.append("END:VEVENT")

    lines.extend(["END:VCALENDAR", ""])
    return "\n".join(lines)


def save_event_data(
    events: list[dict[str, Any]],
    output_dir: str | Path | None = None,
    duration_seconds: float | None = None,
    last_run_success: bool | None = None,
    status: str | None = None,
) -> dict[str, str]:
    """Persist the event snapshot and scrape metadata in SQLite."""
    if output_dir is None:
        output_dir = SETTINGS.output_dir

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    used_event_ids: set[str] = set()
    for event in events:
        if "event_id" not in event:
            id_source = (
                f"{_normalize_title(event.get('venue', ''))}|"
                f"{event.get('source_url', '')}|"
                f"{_normalize_title(event.get('title', ''))}|"
                f"{event.get('date', '')}|{event.get('time', '')}|{event.get('link', '')}"
            )
            event["event_id"] = hashlib.md5(id_source.encode()).hexdigest()[:16]
        event_id = str(event["event_id"])
        if event_id in used_event_ids:
            collision_source = (
                f"{event_id}|{_normalize_title(event.get('venue', ''))}|"
                f"{event.get('source_url', '')}|{event.get('title', '')}|"
                f"{event.get('date', '')}|{event.get('time', '')}|{event.get('link', '')}"
            )
            event["event_id"] = hashlib.md5(collision_source.encode()).hexdigest()[:16]
            while str(event["event_id"]) in used_event_ids:
                event["event_id"] = hashlib.md5(
                    f"{collision_source}|{len(used_event_ids)}".encode()
                ).hexdigest()[:16]
        used_event_ids.add(str(event["event_id"]))

    replace_events(events, output_dir)

    paths = {"database_path": str(output_dir / "venue_events.db")}
    try:
        # Count unique venues
        venues = set(e.get("venue") for e in events if e.get("venue"))

        summary_available = _LAST_SCRAPE_SUMMARY.get("venues_attempted", 0) > 0 and _is_recent_scrape_summary()
        resolved_success = (
            last_run_success
            if last_run_success is not None
            else (
                _LAST_SCRAPE_SUMMARY["venues_succeeded"] > 0
                and bool(events)
                if summary_available
                else bool(events)
            )
        )
        if status:
            resolved_status = status
        elif not resolved_success:
            resolved_status = "failed"
        elif summary_available and _LAST_SCRAPE_SUMMARY.get("fetch_errors", 0):
            resolved_status = "partial"
        else:
            resolved_status = "completed"
        metadata = {
            "run_id": uuid.uuid4().hex,
            "scraper_version": SCRAPER_VERSION,
            "last_scraped": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "event_count": len(events),
            "venue_count": len(venues),
            "duration_seconds": (
                duration_seconds
                if duration_seconds is not None
                else float(_LAST_SCRAPE_SUMMARY.get("duration_seconds", 0.0))
            ),
            "last_run_success": resolved_success,
            "status": resolved_status,
            "venues_attempted": int(_LAST_SCRAPE_SUMMARY.get("venues_attempted", 0)),
            "venues_succeeded": int(_LAST_SCRAPE_SUMMARY.get("venues_succeeded", 0)),
            "fetch_errors": int(_LAST_SCRAPE_SUMMARY.get("fetch_errors", 0)),
            "venue_diagnostics": dict(_LAST_SCRAPE_SUMMARY.get("venue_diagnostics", {})),
            "last_run_summary": (
                f"{int(_LAST_SCRAPE_SUMMARY.get('venues_succeeded', 0))}/"
                f"{int(_LAST_SCRAPE_SUMMARY.get('venues_attempted', 0))} venues succeeded; "
                f"{int(_LAST_SCRAPE_SUMMARY.get('fetch_errors', 0))} fetch errors"
            ),
        }

        record_scrape_run(metadata, output_dir)
    except Exception as e:
        LOGGER.error(f"Failed to save metadata: {e}")

    _LAST_SCRAPE_SUMMARY.update(
        {
            "duration_seconds": 0.0,
            "venues_attempted": 0,
            "venues_succeeded": 0,
            "fetch_errors": 0,
            "venue_diagnostics": {},
        }
    )

    return paths


def save_venue_event_data(
    events: list[dict[str, Any]],
    output_dir: str | Path | None = None,
) -> dict[str, str]:
    """Build the review payload and persist it in SQLite.
    
    Args:
        events: Events to save
        output_dir: Output directory
    
    Returns:
        Dictionary containing the SQLite database path
    """
    if output_dir is None:
        output_dir = SETTINGS.output_dir

    # Build calendar payload
    payload = build_calendar_payload(events, output_dir=output_dir)

    return save_event_data(payload, output_dir=output_dir)


def get_venue_event_data(
    csv_path: str | None = None,
    timeout: int = 20,
    concurrency: int | None = None,
    venue_name_filter: str | None = None,
) -> list[dict[str, Any]]:
    """Main entry point for venue event data collection.
    
    Attempts async scraping with fallback to sync on failure.
    
    Args:
        csv_path: Path to venue catalog CSV
        timeout: Request timeout
        concurrency: Async concurrency level
        venue_name_filter: Optional filter for specific venue
    
    Returns:
        List of events from all venues
    """
    if csv_path is None:
        csv_path = str(SETTINGS.output_dir.parent / "venues_event_list.csv")

    if concurrency is None:
        concurrency = SETTINGS.scraper_concurrency

    LOGGER.info(
        "Starting scrape: catalog=%s concurrency=%s timeout=%ss filter=%s",
        csv_path,
        concurrency,
        timeout,
        venue_name_filter or "all venues",
    )
    try:
        # Try async first
        results = asyncio.run(
            async_scrape_all_venues(
                csv_path,
                timeout=timeout,
                concurrency=concurrency,
                venue_name_filter=venue_name_filter,
            )
        )
        if any(result.get("diagnostics", {}).get("fetch_errors", 0) for result in results):
            LOGGER.warning("Async scrape returned fetch errors; retrying failed venues synchronously")
            results = _retry_failed_venues(
                csv_path,
                results,
                timeout=timeout,
                venue_name_filter=venue_name_filter,
            )
    except Exception as e:
        LOGGER.warning(f"Async scraping failed, falling back to sync: {e}")
        # Fallback to sync
        results = scrape_all_venues(
            csv_path,
            timeout=timeout,
            venue_name_filter=venue_name_filter,
        )

    # Flatten events from all venues
    all_events = []
    for result in results:
        all_events.extend(result.get("events", []))

    LOGGER.info("Scrape finished: venues=%s events=%s", len(results), len(all_events))
    return all_events

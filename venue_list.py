"""Backward-compatibility shim for scraper.venue_list module.

This module re-exports all public symbols from scraper.venue_list
while keeping a root-level module namespace that tools and tests can patch.
"""

import asyncio
import time
from datetime import datetime, timezone
from typing import Any

from bs4 import BeautifulSoup

from scraper import venue_list as _scraper_venue_list
from scraper.generic_scraper import GenericVenueScraper

VenueScrapeSession = _scraper_venue_list.VenueScrapeSession


def _normalize_title(title: str) -> str:
    return _scraper_venue_list._normalize_title(title)


def _absolute_url(url: str, base_url: str) -> str:
    return _scraper_venue_list._absolute_url(url, base_url)


def _is_fetchable_url(url: str) -> bool:
    return _scraper_venue_list._is_fetchable_url(url)


def _build_fetch_headers() -> dict[str, str]:
    return _scraper_venue_list._build_fetch_headers()


def _parse_structured_date(date_string: str) -> tuple[str, str]:
    return _scraper_venue_list._parse_structured_date(date_string)


def _format_date(date_text: str, year: int | None = None) -> str:
    return _scraper_venue_list._format_date(date_text, year=year)


def _looks_like_silly_title(title: str) -> bool:
    return _scraper_venue_list._looks_like_silly_title(title)


def _is_junk_event(event: dict[str, Any]) -> bool:
    return _scraper_venue_list._is_junk_event(event)


def _extract_structured_events(soup: BeautifulSoup, venue_name: str, source_url: str) -> list[dict[str, Any]]:
    return _scraper_venue_list._extract_structured_events(soup, venue_name, source_url)


def _extract_pagination_links(html: str, base_url: str) -> list[str]:
    return _scraper_venue_list._extract_pagination_links(html, base_url)


def _generate_pagination_candidates(base_url: str) -> list[str]:
    return _scraper_venue_list._generate_pagination_candidates(base_url)


def _postprocess_events(events: list[dict[str, Any]], venue_name: str, source_url: str, diagnostics: dict[str, int] | None = None) -> list[dict[str, Any]]:
    return _scraper_venue_list._postprocess_events(events, venue_name, source_url, diagnostics=diagnostics)


def _enrich_events_from_detail_pages(
    events: list[dict[str, Any]],
    venue_name: str,
    source_url: str,
    timeout: int,
    session: Any | None,
    diagnostics: dict[str, int] | None = None,
) -> list[dict[str, Any]]:
    if diagnostics is None:
        diagnostics = {}
    return _scraper_venue_list._enrich_events_from_detail_pages(
        events,
        venue_name,
        source_url,
        timeout,
        session,
        diagnostics,
    )


async def _enrich_events_from_detail_pages_async(
    events: list[dict[str, Any]],
    venue_name: str,
    source_url: str,
    timeout: int,
    session: Any,
    diagnostics: dict[str, int],
) -> list[dict[str, Any]]:
    return await _scraper_venue_list._enrich_events_from_detail_pages_async(
        events,
        venue_name,
        source_url,
        timeout,
        session,
        diagnostics,
    )


def async_fetch_page(url: str, timeout: int = 20, session: Any | None = None, venue_name: str | None = None, browser: Any | None = None, force_js: bool = False) -> str:
    return _scraper_venue_list.async_fetch_page(url, timeout=timeout, session=session, venue_name=venue_name, browser=browser, force_js=force_js)


def fetch_page(url: str, timeout: int = 20, session: Any | None = None, max_retries: int = 2, backoff_base_seconds: float = 1.0, venue_name: str | None = None, browser: Any | None = None, force_js: bool = False) -> str:
    return _scraper_venue_list.fetch_page(url, timeout=timeout, session=session, max_retries=max_retries, backoff_base_seconds=backoff_base_seconds, venue_name=venue_name, browser=browser, force_js=force_js)


def resolve_candidate_urls(venue_name: str, source_url: str) -> list[str]:
    return _scraper_venue_list.resolve_candidate_urls(venue_name, source_url)


def extract_event_details_from_html(html: str, venue_name: str, source_url: str, diagnostics: dict[str, int] | None = None) -> list[dict[str, Any]]:
    return _scraper_venue_list.extract_event_details_from_html(html, venue_name, source_url, diagnostics=diagnostics)


def scrape_venue_events(venue_row: dict[str, Any], timeout: int = 20, session: Any | None = None) -> dict[str, Any]:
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
            "candidate_count": 0,
            "candidates_attempted": 0,
            "selected_candidate": "",
        },
    }
    if not venue_name or not source_url:
        return result

    try:
        scraper = get_scraper_for_venue(venue_name, source_url)
    except Exception:
        scraper = None

    if scraper is not None and isinstance(scraper, GenericVenueScraper):
        scraper = None

    candidates = scraper.candidate_urls() if scraper is not None else resolve_candidate_urls(venue_name, source_url)
    if not candidates:
        return result
    result["diagnostics"]["candidate_count"] = len(candidates)

    session_obj = VenueScrapeSession(venue_name, source_url, candidate_urls=[candidates[0]])

    while session_obj.pending_urls and len(session_obj.scraped_urls) < _scraper_venue_list._MAX_PAGINATION_PAGES:
        url = session_obj.pending_urls.pop(0)
        session_obj.mark_scraped(url)
        if not _is_fetchable_url(url):
            continue
        try:
            result["diagnostics"]["candidates_attempted"] += 1
            if scraper is not None:
                html = scraper.fetch_page(url, timeout=timeout, session=session)
            else:
                if session is None:
                    html = fetch_page(url, timeout=timeout)
                else:
                    html = fetch_page(url, timeout=timeout, session=session)
            if scraper is not None:
                events = scraper.parse_events(html, url, diagnostics=result["diagnostics"])
            else:
                events = extract_event_details_from_html(html, venue_name, url, diagnostics=result["diagnostics"])
            result["diagnostics"]["selected_candidate"] = url

            if events:
                session_obj.add_events(events)
            if url != session_obj.primary_url:
                result["diagnostics"]["pagination_pages"] = result["diagnostics"].get("pagination_pages", 0) + 1
            for page_url in _extract_pagination_links(html, url):
                session_obj.enqueue(page_url)
        except Exception:
            result["diagnostics"]["fetch_errors"] += 1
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


def scrape_all_venues(csv_path: str, timeout: int = 20, venue_name_filter: str | None = None) -> list[dict[str, Any]]:
    catalog = load_venue_catalog(csv_path, venue_name_filter=venue_name_filter)
    results = []
    with __import__("requests").Session() as session:
        for row in catalog:
            try:
                result = scrape_venue_events(row, timeout=timeout, session=session)
                results.append(result)
            except Exception:
                pass
    return results


async def async_scrape_venue_events(venue_row: dict[str, Any], session: Any, semaphore: Any, timeout: int = 20) -> dict[str, Any]:
    async with semaphore:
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
                "candidate_count": 0,
                "candidates_attempted": 0,
                "selected_candidate": "",
            },
        }

        if not venue_name or not source_url:
            return result

        scraper_factory = globals().get("get_scraper_for_venue", _scraper_venue_list.get_scraper_for_venue)
        scraper = None
        try:
            scraper = scraper_factory(venue_name, source_url)
        except Exception:
            scraper = None

        if scraper is not None:
            candidates = scraper.candidate_urls()
            if not candidates:
                return result
            result["diagnostics"]["candidate_count"] = len(candidates)

            events = []
            selected_url = ""
            selected_html = ""
            for candidate_url in candidates:
                try:
                    result["diagnostics"]["candidates_attempted"] += 1
                    html = await scraper.fetch_page_async(candidate_url, timeout=timeout, session=session)
                    candidate_events = scraper.parse_events(html, candidate_url, diagnostics=result["diagnostics"])
                    if candidate_events:
                        events = candidate_events
                        selected_url = candidate_url
                        selected_html = html
                        result["diagnostics"]["selected_candidate"] = candidate_url
                        break
                except Exception:
                    result["diagnostics"]["fetch_errors"] += 1

            pending_urls = _extract_pagination_links(selected_html, selected_url) if selected_html else []
            scraped_urls = {selected_url} if selected_html else set()
            collected_events = list(events)
            while pending_urls and len(scraped_urls) < _scraper_venue_list._MAX_PAGINATION_PAGES:
                page_url = pending_urls.pop(0)
                if page_url in scraped_urls:
                    continue
                scraped_urls.add(page_url)
                try:
                    page_html = await scraper.fetch_page_async(page_url, timeout=timeout, session=session)
                    page_events = scraper.parse_events(page_html, page_url, diagnostics=result["diagnostics"])
                    collected_events.extend(page_events)
                    result["diagnostics"]["pagination_pages"] = result["diagnostics"].get("pagination_pages", 0) + 1
                    for next_page in _extract_pagination_links(page_html, page_url):
                        if next_page not in scraped_urls and next_page not in pending_urls:
                            pending_urls.append(next_page)
                except Exception:
                    result["diagnostics"]["fetch_errors"] += 1

            if pending_urls:
                result["diagnostics"]["pagination_limit_reached"] = 1

            enriched_events = await _enrich_events_from_detail_pages_async(
                collected_events,
                venue_name,
                source_url,
                timeout,
                session,
                result["diagnostics"],
            )
            result["events"] = _postprocess_events(enriched_events, venue_name, source_url, result["diagnostics"])
            return result

        return await _scraper_venue_list.async_scrape_venue_events(venue_row, session, semaphore, timeout=timeout)


async def async_scrape_all_venues(csv_path: str, timeout: int = 20, concurrency: int = 5, venue_name_filter: str | None = None) -> list[dict[str, Any]]:
    started_at = time.monotonic()
    catalog = load_venue_catalog(csv_path, venue_name_filter=venue_name_filter)
    semaphore = asyncio.Semaphore(concurrency)
    tasks = []
    async with __import__("aiohttp").ClientSession() as session:
        for row in catalog:
            tasks.append(async_scrape_venue_events(row, session, semaphore, timeout=timeout))

        results = []
        venues_succeeded = 0
        fetch_errors = 0
        for coro in asyncio.as_completed(tasks):
            try:
                result = await coro
                results.append(result)
                diagnostics = result.get("diagnostics", {})
                if diagnostics.get("fetch_errors", 0) == 0:
                    venues_succeeded += 1
                fetch_errors += diagnostics.get("fetch_errors", 0)
            except Exception:
                fetch_errors += 1
                continue
        _scraper_venue_list._LAST_SCRAPE_SUMMARY.update(
            {
                "duration_seconds": round(time.monotonic() - started_at, 3),
                "venues_attempted": len(catalog),
                "venues_succeeded": venues_succeeded,
                "fetch_errors": fetch_errors,
                "venue_diagnostics": _scraper_venue_list._build_venue_diagnostics(results),
            }
        )
        return results


def load_venue_catalog(csv_path: str, venue_name_filter: str | None = None) -> list[dict[str, Any]]:
    return _scraper_venue_list.load_venue_catalog(csv_path, venue_name_filter=venue_name_filter)


def _deterministic_low_confidence_review(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return _scraper_venue_list._deterministic_low_confidence_review(events)


def build_calendar_payload(events: list[dict[str, Any]], output_dir: str | Any | None = None) -> list[dict[str, Any]]:
    return _scraper_venue_list.build_calendar_payload(events, output_dir=output_dir)


def generate_ics_calendar(events: list[dict[str, Any]]) -> str:
    return _scraper_venue_list.generate_ics_calendar(events)


def save_event_data(
    events: list[dict[str, Any]],
    output_dir: str | Any | None = None,
    duration_seconds: float | None = None,
    last_run_success: bool | None = None,
    status: str | None = None,
) -> dict[str, str]:
    return _scraper_venue_list.save_event_data(
        events,
        output_dir=output_dir,
        duration_seconds=duration_seconds,
        last_run_success=last_run_success,
        status=status,
    )


def save_venue_event_data(events: list[dict[str, Any]], output_dir: str | Any | None = None) -> dict[str, str]:
    return _scraper_venue_list.save_venue_event_data(events, output_dir=output_dir)


def get_venue_event_data(csv_path: str | None = None, timeout: int = 20, concurrency: int | None = None, venue_name_filter: str | None = None) -> list[dict[str, Any]]:
    started_at = time.monotonic()
    if csv_path is None:
        csv_path = str(__import__("pathlib").Path(__file__).resolve().parent / "venues_event_list.csv")

    if concurrency is None:
        concurrency = 5

    try:
        results = asyncio.run(
            async_scrape_all_venues(
                csv_path,
                timeout=timeout,
                concurrency=concurrency,
                venue_name_filter=venue_name_filter,
            )
        )
        async_fetch_errors = sum(
            int(result.get("diagnostics", {}).get("fetch_errors", 0))
            for result in results
        )
        if async_fetch_errors:
            failed_names = {
                result.get("venue")
                for result in results
                if result.get("diagnostics", {}).get("fetch_errors", 0)
            }
            catalog = load_venue_catalog(csv_path, venue_name_filter=venue_name_filter)
            if not catalog:
                results = scrape_all_venues(csv_path, timeout=timeout, venue_name_filter=venue_name_filter)
                catalog = []
            if catalog:
                results_by_venue = {result.get("venue"): result for result in results}
                failed_names.update(row["venue"] for row in catalog if row["venue"] not in results_by_venue)
                with __import__("requests").Session() as session:
                    for row in catalog:
                        if row["venue"] in failed_names:
                            results_by_venue[row["venue"]] = scrape_venue_events(row, timeout=timeout, session=session)
                results = [results_by_venue[row["venue"]] for row in catalog if row["venue"] in results_by_venue]
    except Exception:
        results = scrape_all_venues(csv_path, timeout=timeout, venue_name_filter=venue_name_filter)

    all_events = []
    for result in results:
        all_events.extend(result.get("events", []))
    diagnostics = [result.get("diagnostics", {}) for result in results]
    _scraper_venue_list._LAST_SCRAPE_SUMMARY.update(
        {
            "duration_seconds": round(time.monotonic() - started_at, 3),
            "venues_attempted": len(results),
            "venues_succeeded": sum(item.get("fetch_errors", 0) == 0 for item in diagnostics),
            "fetch_errors": sum(int(item.get("fetch_errors", 0)) for item in diagnostics),
            "venue_diagnostics": _scraper_venue_list._build_venue_diagnostics(results),
            "updated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        }
    )
    return all_events


def get_scraper_for_venue(venue_name: str, source_url: str, helper_source: Any | None = None) -> Any:
    from scraper.registry import get_scraper_for_venue as impl

    return impl(venue_name, source_url, helper_source=helper_source)


__all__ = [
    "asyncio",
    "time",
    "Any",
    "BeautifulSoup",
    "VenueScrapeSession",
    "_normalize_title",
    "_absolute_url",
    "_is_fetchable_url",
    "_build_fetch_headers",
    "_parse_structured_date",
    "_format_date",
    "_looks_like_silly_title",
    "_is_junk_event",
    "_extract_structured_events",
    "_extract_pagination_links",
    "_generate_pagination_candidates",
    "_postprocess_events",
    "async_fetch_page",
    "fetch_page",
    "resolve_candidate_urls",
    "extract_event_details_from_html",
    "scrape_venue_events",
    "scrape_all_venues",
    "async_scrape_venue_events",
    "async_scrape_all_venues",
    "load_venue_catalog",
    "_deterministic_low_confidence_review",
    "build_calendar_payload",
    "generate_ics_calendar",
    "save_event_data",
    "save_venue_event_data",
    "get_venue_event_data",
    "get_scraper_for_venue",
]

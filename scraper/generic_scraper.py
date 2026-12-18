from __future__ import annotations

import inspect
import sys
from typing import Any

from .base_scraper import VenueScraper


def _load_helpers_from_source(helper_source: Any | None) -> tuple[type, type, type, type, type, type]:
    if helper_source is None:
        return _load_venue_list_helpers()

    if isinstance(helper_source, dict):
        source = helper_source
    else:
        source = vars(helper_source)

    return (
        source["resolve_candidate_urls"],
        source["_generate_pagination_candidates"],
        source["_is_fetchable_url"],
        source["async_fetch_page"],
        source["extract_event_details_from_html"],
        source["fetch_page"],
    )


def _load_venue_list_helpers() -> tuple[
    type, type, type, type, type, type
]:
    root_venue_list = sys.modules.get("venue_list")
    if root_venue_list is None:
        frame = inspect.currentframe()
        try:
            while frame is not None:
                globals_map = frame.f_globals
                if globals_map.get("__name__") == "venue_list":
                    return (
                        globals_map["resolve_candidate_urls"],
                        globals_map["_generate_pagination_candidates"],
                        globals_map["_is_fetchable_url"],
                        globals_map["async_fetch_page"],
                        globals_map["extract_event_details_from_html"],
                        globals_map["fetch_page"],
                    )
                frame = frame.f_back
        finally:
            del frame
        import venue_list as root_venue_list

    return (
        root_venue_list.resolve_candidate_urls,
        root_venue_list._generate_pagination_candidates,
        root_venue_list._is_fetchable_url,
        root_venue_list.async_fetch_page,
        root_venue_list.extract_event_details_from_html,
        root_venue_list.fetch_page,
    )


class GenericVenueScraper(VenueScraper):
    def __init__(self, venue_name: str, source_url: str, helper_source: Any | None = None) -> None:
        super().__init__(venue_name, source_url, helper_source=helper_source)

    def candidate_urls(self) -> list[str]:
        resolve_candidate_urls, _generate_pagination_candidates, *_ = _load_helpers_from_source(self.helper_source)
        candidates = resolve_candidate_urls(self.venue_name, self.source_url)
        candidates.extend(_generate_pagination_candidates(self.source_url))
        return candidates

    def parse_events(self, html: str, source_url: str, diagnostics: dict[str, int] | None = None) -> list[dict[str, Any]]:
        _, _, _, _, extract_event_details_from_html, _ = _load_helpers_from_source(self.helper_source)
        return extract_event_details_from_html(html, self.venue_name, source_url, diagnostics=diagnostics)

    def fetch_page(self, url: str, timeout: int = 20, browser: Any | None = None, session: Any | None = None) -> str:
        _, _, _is_fetchable_url, _, _, fetch_page = _load_helpers_from_source(self.helper_source)
        if not _is_fetchable_url(url):
            raise RuntimeError(f"Unsupported URL: {url}")

        fetch_func = fetch_page
        sig = inspect.signature(fetch_func)
        kwargs: dict[str, Any] = {"timeout": timeout}
        if "session" in sig.parameters:
            kwargs["session"] = session
        if "browser" in sig.parameters:
            kwargs["browser"] = browser
        if "venue_name" in sig.parameters:
            kwargs["venue_name"] = self.venue_name
        if self.should_use_js(url) and "force_js" in sig.parameters:
            kwargs["force_js"] = True
        return fetch_func(url, **kwargs)

    async def fetch_page_async(self, url: str, timeout: int = 20, browser: Any | None = None, session: Any | None = None) -> str:
        _, _, _is_fetchable_url, async_fetch_page, _, _ = _load_helpers_from_source(self.helper_source)
        if not _is_fetchable_url(url):
            raise RuntimeError(f"Unsupported URL: {url}")

        fetch_func = async_fetch_page
        sig = inspect.signature(fetch_func)
        args = [session, url] if "session" in sig.parameters and "url" in sig.parameters else [url]
        kwargs: dict[str, Any] = {"timeout": timeout}
        if "browser" in sig.parameters:
            kwargs["browser"] = browser
        if "venue_name" in sig.parameters:
            kwargs["venue_name"] = self.venue_name
        if self.should_use_js(url) and "force_js" in sig.parameters:
            kwargs["force_js"] = True
        return await fetch_func(*args, **kwargs)

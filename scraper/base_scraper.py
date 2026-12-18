from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class VenueScraper(ABC):
    """Base scraper abstraction for venue-specific and generic event sources."""

    def __init__(self, venue_name: str, source_url: str, helper_source: Any | None = None) -> None:
        self.venue_name = venue_name
        self.source_url = source_url
        self.helper_source = helper_source

    @abstractmethod
    def candidate_urls(self) -> list[str]:
        raise NotImplementedError

    @abstractmethod
    def parse_events(self, html: str, source_url: str, diagnostics: dict[str, int] | None = None) -> list[dict[str, Any]]:
        raise NotImplementedError

    def should_use_js(self, url: str) -> bool:
        return False

    @abstractmethod
    def fetch_page(self, url: str, timeout: int = 20, browser: Any | None = None, session: Any | None = None) -> str:
        raise NotImplementedError

    @abstractmethod
    async def fetch_page_async(self, url: str, timeout: int = 20, browser: Any | None = None, session: Any | None = None) -> str:
        raise NotImplementedError

    def normalize_name(self) -> str:
        return self.venue_name.strip().lower()

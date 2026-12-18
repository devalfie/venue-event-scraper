from __future__ import annotations

import re
from typing import Any

from .base_scraper import VenueScraper
from .generic_scraper import GenericVenueScraper
from .plugins import (
    CoOpLiveScraper,
    EventCardVenueScraper,
    FirstDirectArenaScraper,
    LowCountVenueScraper,
    MotorpointArenaScraper,
    StandardEventsWhatsOnScraper,
    TottenhamHotspurScraper,
)


_REGISTRY: dict[str, type[VenueScraper]] = {
    "co op live manchester": CoOpLiveScraper,
    "sheffield city hall": EventCardVenueScraper,
    "the o2 belfast": EventCardVenueScraper,
    "utilita arena sheffield": EventCardVenueScraper,
    "first direct arena leeds": StandardEventsWhatsOnScraper,
    "motorpoint arena nottingham": MotorpointArenaScraper,
    "tottenham hotspur stadium london": StandardEventsWhatsOnScraper,
    "utilita arena newcastle": StandardEventsWhatsOnScraper,
    "the london palladium": StandardEventsWhatsOnScraper,
    "theatre royal concert hall nottingham": StandardEventsWhatsOnScraper,
}


def _normalize_registry_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", name.strip().lower()).strip()


def register_scraper(name: str, scraper_class: type[VenueScraper]) -> None:
    normalized = _normalize_registry_name(name)
    _REGISTRY[normalized] = scraper_class


def get_scraper_for_venue(venue_name: str, source_url: str, helper_source: Any | None = None) -> VenueScraper:
    normalized = _normalize_registry_name(venue_name)
    scraper_class = _REGISTRY.get(normalized, GenericVenueScraper)
    return scraper_class(venue_name, source_url, helper_source=helper_source)


def list_registered_scrapers() -> list[str]:
    return sorted(_REGISTRY.keys())

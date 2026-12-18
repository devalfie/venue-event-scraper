"""Venue configuration and metadata for the scraper."""

from pathlib import Path

# Cache path for selector validation
SELECTOR_CACHE_PATH = Path(__file__).parent / "data" / ".selector_cache.json"

# Venue-specific fallback URLs for venues that don't have standard event listing pages
VENUE_FALLBACKS = {
    "co op live manchester": [
        "https://www.cooplive.com/",
    ],
    "tottenham hotspur stadium london": [
        "https://www.tottenhamhotspur.com/events/",
    ],
    "the o2 london": [
        "https://www.theo2.co.uk/events",
    ],
}

# Venues requiring JavaScript rendering for full content
VENUE_JS_RENDER = {
    "co op live manchester",
    "the o2 london",
    "tottenham hotspur stadium london",
}

# Venue-specific CSS selectors for extracting events
VENUE_SELECTORS = {
    "co op live manchester": [
        ".eventCard",
        "li[data-entry-id]",
        ".event-item",
        ".entry",
    ],
    "tottenham hotspur stadium london": [
        ".w-event-listing__event",
        ".w-event-listing__event-link",
        ".eventItem",
        ".entry",
    ],
}

def _normalize_name(name: str) -> str:
    """Normalize venue names for consistent comparison."""
    if not name:
        return ""
    return name.lower().strip()

def get_selectors_for_venue(venue_name: str) -> list[str]:
    """Get CSS selectors to use for a specific venue."""
    normalized = _normalize_name(venue_name)
    
    # Return venue-specific selectors if available, otherwise generic ones
    if normalized in VENUE_SELECTORS:
        selectors = VENUE_SELECTORS[normalized]
    else:
        selectors = []
    
    # Always include generic fallback selectors
    generic_selectors = [
        ".eventItem",
        ".event-item",
        ".event-card",
        ".entry",
        "[data-event]",
        ".event",
    ]
    
    return (selectors + generic_selectors) if selectors else generic_selectors

def should_force_js_render(venue_name: str) -> bool:
    """Check if a venue requires JavaScript rendering."""
    return _normalize_name(venue_name) in VENUE_JS_RENDER

def get_fallback_urls(venue_name: str) -> list[str]:
    """Get fallback URLs for a venue."""
    return VENUE_FALLBACKS.get(_normalize_name(venue_name), [])

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
import uvicorn

from config import SETTINGS
from scraper.database import get_event_counts_by_venue, get_events, get_latest_scrape_run
from scraper.review_queue import apply_review_action, load_review_queue
from scraper.local_ai import normalize_confidence
from venue_list import generate_ics_calendar

ROOT = Path(__file__).resolve().parent
OUTPUT_DIR = SETTINGS.output_dir
API_KEY = SETTINGS.api_key

app = FastAPI(title="Venue Data Scraper API", version="0.1.0")
HTML_VIEW_DIR = OUTPUT_DIR / "htmlview"
HTML_VIEW_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/htmlview", StaticFiles(directory=HTML_VIEW_DIR, html=True), name="htmlview")


@app.get("/", include_in_schema=False)
async def html_view() -> FileResponse:
    return FileResponse(HTML_VIEW_DIR / "index.html")


def _require_api_key(x_api_key: str | None = Header(None)) -> None:
    if API_KEY and x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="Invalid API key")


def _slugify(value: str) -> str:
    return "-".join(
        part for part in re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-").split("-") if part
    )


def _load_json(file_name: str) -> list[dict[str, Any]]:
    if file_name == "venue_events.json":
        return get_events(OUTPUT_DIR)
    return []


def _load_review_queue() -> dict[str, Any]:
    return load_review_queue(output_dir=OUTPUT_DIR)


def _parse_date(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid date: {value}") from exc


def _filter_events(
    events: list[dict[str, Any]],
    venue: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    search: str | None = None,
    review_status: str | None = None,
    confidence_min: float | None = None,
    confidence_max: float | None = None,
    *,
    limit: int | None = None,
    offset: int | None = None,
) -> list[dict[str, Any]]:
    validated_date_from = _parse_date(date_from)
    validated_date_to = _parse_date(date_to)
    if validated_date_from and validated_date_to and validated_date_from > validated_date_to:
        raise HTTPException(status_code=400, detail="date_from cannot be after date_to")

    filtered = []
    for event in events:
        if venue and _slugify(event.get("venue", "")) != _slugify(venue):
            continue
        if validated_date_from and event.get("date") and event["date"] < validated_date_from:
            continue
        if validated_date_to and event.get("date") and event["date"] > validated_date_to:
            continue
        if review_status and str(event.get("review_status", "")).lower() != review_status.lower():
            continue
        if confidence_min is not None:
            if normalize_confidence(event.get("confidence_score", event.get("score", 0))) < confidence_min:
                continue
        if confidence_max is not None:
            if normalize_confidence(event.get("confidence_score", event.get("score", 0))) > confidence_max:
                continue
        if search:
            target = " ".join([event.get("title", ""), event.get("venue", ""), event.get("link", ""), event.get("source_url", "")]).lower()
            if search.lower() not in target:
                continue
        filtered.append(event)

    start = offset or 0
    if start < 0:
        raise HTTPException(status_code=400, detail="offset must be non-negative")
    if limit is not None and limit < 0:
        raise HTTPException(status_code=400, detail="limit must be non-negative")
    if limit is not None:
        return filtered[start : start + limit]
    return filtered[start:]


def _load_metadata() -> dict[str, Any]:
    return get_latest_scrape_run(OUTPUT_DIR)


@app.get("/health")
async def health() -> dict[str, Any]:
    metadata = _load_metadata()
    events = _load_json("venue_events.json")
    last_run_success = bool(metadata.get("last_run_success", False))
    status_text = str(metadata.get("status", "unknown"))
    freshness_seconds = None
    if metadata.get("last_scraped"):
        try:
            scraped_at = datetime.fromisoformat(str(metadata["last_scraped"]).replace("Z", "+00:00"))
            freshness_seconds = max(0.0, (datetime.now(timezone.utc) - scraped_at).total_seconds())
        except ValueError:
            freshness_seconds = None
    if status_text in {"failed", "partial"} or not last_run_success:
        health_status = "degraded"
    elif freshness_seconds is not None and freshness_seconds > SETTINGS.max_data_age_hours * 3600:
        health_status = "degraded"
    elif not events:
        health_status = "degraded"
    else:
        health_status = "ok"
    payload = {
        "status": health_status,
        "data_available": bool(events),
        "event_count": metadata.get("event_count", len(events)),
        "last_scraped": metadata.get("last_scraped"),
        "last_run_success": last_run_success,
        "venue_count": metadata.get("venue_count", 0),
        "status_text": status_text,
        "last_run_summary": metadata.get("last_run_summary") or f"{metadata.get('event_count', len(events))} events across {metadata.get('venue_count', 0)} venues",
        "duration_seconds": metadata.get("duration_seconds", 0.0),
        "fetch_errors": metadata.get("fetch_errors", 0),
        "freshness_seconds": freshness_seconds,
        "run_id": metadata.get("run_id"),
        "scraper_version": metadata.get("scraper_version"),
    }
    return payload


@app.get("/venues")
async def list_venues(api_key: None = Depends(_require_api_key)) -> list[dict[str, Any]]:
    return get_event_counts_by_venue(OUTPUT_DIR)


@app.get("/events")
async def list_events(
    venue: str | None = Query(None),
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
    search: str | None = Query(None),
    review_status: str | None = Query(None),
    confidence_min: float | None = Query(None, ge=0.0, le=1.0),
    confidence_max: float | None = Query(None, ge=0.0, le=1.0),
    limit: int | None = Query(None, ge=0),
    offset: int | None = Query(None, ge=0),
    api_key: None = Depends(_require_api_key),
) -> Response:
    events = _load_json("venue_events.json")
    filtered_events = _filter_events(
        events,
        venue=venue,
        date_from=date_from,
        date_to=date_to,
        search=search,
        review_status=review_status,
        confidence_min=confidence_min,
        confidence_max=confidence_max,
    )
    start = offset or 0
    paged_events = filtered_events[start : start + limit] if limit is not None else filtered_events[start:]

    headers = {
        "X-Total-Count": str(len(filtered_events)),
        "X-Returned-Count": str(len(paged_events)),
        "X-Offset": str(start),
        "X-Limit": str(limit if limit is not None else ""),
    }
    return JSONResponse(content=paged_events, headers=headers)


@app.get("/review-queue")
async def review_queue(api_key: None = Depends(_require_api_key)) -> dict[str, Any]:
    return _load_review_queue()


@app.post("/review-queue/{event_id}/{action}")
async def review_action(
    event_id: str,
    action: str,
    reviewer: str | None = Query(None),
    notes: str | None = Query(None),
    corrected_fields: str | None = Query(None),
    api_key: None = Depends(_require_api_key),
) -> dict[str, Any]:
    try:
        payload = None
        if corrected_fields:
            payload = json.loads(corrected_fields)
        result = apply_review_action(
            event_id=event_id,
            action=action,
            reviewer=reviewer,
            notes=notes,
            corrected_fields=payload,
            output_dir=OUTPUT_DIR,
        )
        return result
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid corrected_fields JSON: {exc}")


@app.get("/calendar.ics", response_class=PlainTextResponse)
async def calendar_full(api_key: None = Depends(_require_api_key)) -> Response:
    events = _load_json("venue_events.json")
    if not events:
        raise HTTPException(status_code=503, detail="Calendar data not available")
    content = generate_ics_calendar(events)
    return Response(content=content, media_type="text/calendar")


@app.get("/calendar/{venue_slug}.ics", response_class=PlainTextResponse)
async def calendar_venue(venue_slug: str, api_key: None = Depends(_require_api_key)) -> Response:
    events = _load_json("venue_events.json")
    if not events:
        raise HTTPException(status_code=503, detail="Calendar data not available")
    filtered = [event for event in events if _slugify(event.get("venue", "")) == venue_slug.lower()]
    if not filtered:
        raise HTTPException(status_code=404, detail="Venue not found or no events available")
    content = generate_ics_calendar(filtered)
    return Response(content=content, media_type="text/calendar")


if __name__ == "__main__":
    uvicorn.run(
        "api:app",
        host=SETTINGS.api_host,
        port=SETTINGS.api_port,
        reload=False,
    )

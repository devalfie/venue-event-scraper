from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .database import append_review_history as append_database_review_history
from .database import get_events, get_review_items, update_event
from .local_ai import normalize_confidence

REVIEW_QUEUE_FILENAME = "review_queue.json"
REVIEW_HISTORY_FILENAME = "review_history.jsonl"


def _output_dir(output_dir: str | Path | None = None) -> Path:
    if output_dir is None:
        output_dir = Path(__file__).resolve().parent.parent / "data"
    return Path(output_dir)


def load_review_queue(output_dir: str | Path | None = None) -> dict[str, Any]:
    resolved_output_dir = _output_dir(output_dir)
    if not (resolved_output_dir / "venue_events.db").exists() and (resolved_output_dir / REVIEW_QUEUE_FILENAME).exists():
        try:
            import json

            with open(resolved_output_dir / REVIEW_QUEUE_FILENAME, "r", encoding="utf-8") as handle:
                legacy_data = json.load(handle)
            if isinstance(legacy_data, dict) and isinstance(legacy_data.get("review_items"), list):
                review_items = legacy_data["review_items"]
            else:
                return {"review_items": []}
        except (OSError, ValueError, TypeError):
            return {"review_items": []}
    else:
        review_items = get_review_items(resolved_output_dir)
    return {"review_items": review_items, "item_count": len(review_items)}


def save_review_queue(queue: dict[str, Any], output_dir: str | Path | None = None) -> None:
    for item in queue.get("review_items", []):
        update_event(item, _output_dir(output_dir))


def append_review_history(entry: dict[str, Any], output_dir: str | Path | None = None) -> None:
    append_database_review_history(entry, _output_dir(output_dir))


def _find_review_item(queue: dict[str, Any], event_id: str) -> dict[str, Any] | None:
    for item in queue.get("review_items", []):
        if item.get("event_id") == event_id:
            return item
    return None


def _normalize_review_item(item: dict[str, Any]) -> dict[str, Any]:
    item.setdefault("original_data", item.get("original_data", {}))
    item.setdefault("final_data", item.get("final_data", {}))
    item.setdefault("change_log", item.get("change_log", []))
    return item


def apply_review_action(
    event_id: str,
    action: str,
    reviewer: str | None = None,
    notes: str | None = None,
    corrected_fields: dict[str, Any] | None = None,
    output_dir: str | Path | None = None,
) -> dict[str, Any]:
    queue = load_review_queue(output_dir=output_dir)
    item = _find_review_item(queue, event_id)
    if item is None:
        raise ValueError(f"Review item not found: {event_id}")

    _normalize_review_item(item)
    old_status = item.get("review_status")
    status_map = {
        "approve": "approved",
        "reject": "rejected",
        "correct": "corrected",
        "ignore": "ignored",
        "defer": "pending",
        "reopen": "pending",
    }
    normalized_action = action.lower()
    if normalized_action not in status_map:
        raise ValueError(f"Unsupported review action: {action}")

    item["review_status"] = status_map[normalized_action]
    if reviewer is not None:
        item["reviewer"] = reviewer
    item["reviewed_at"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    if notes is not None:
        item["review_notes"] = notes

    if corrected_fields:
        for key, value in corrected_fields.items():
            before = item.get("final_data", {}).get(key, item.get(key))
            updated = False
            if key in item:
                item[key] = value
                updated = True
            item["final_data"][key] = value
            if before != value:
                item["change_log"].append(
                    {
                        "field": key,
                        "before": before,
                        "after": value,
                        "changed_at": item["reviewed_at"],
                    }
                )
            if key == "confidence_score":
                try:
                    item["confidence_score"] = normalize_confidence(value)
                except (TypeError, ValueError):
                    pass
            elif key == "review_status":
                item["review_status"] = str(value)
            elif not updated:
                item[key] = value

    append_review_history(
        {
            "event_id": event_id,
            "action": normalized_action,
            "reviewer": reviewer,
            "notes": notes,
            "corrected_fields": corrected_fields or {},
            "old_status": old_status,
            "new_status": item["review_status"],
        },
        output_dir=output_dir,
    )
    save_review_queue(queue, output_dir=output_dir)
    return item


def build_review_queue(events: list[dict[str, Any]], output_dir: str | Path | None = None) -> dict[str, Any]:
    output_dir = _output_dir(output_dir)
    pending_items = [event for event in events if event.get("review_status") == "pending"]
    if pending_items:
        from .database import replace_events

        replace_events(events, output_dir)
    queue = {"review_items": pending_items, "item_count": len(pending_items)}
    return queue

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ConfidenceResult:
    score: float
    reasons: list[str]
    status: str


def score_event(event: dict[str, Any]) -> ConfidenceResult:
    """Score an event using explainable source evidence only.

    Missing fields reduce confidence but do not reject an event when it has a
    usable event-specific link. Rejection is reserved for positive evidence
    that the candidate is navigation or otherwise not an event.
    """
    score = 0.0
    reasons: list[str] = []
    title = str(event.get("title") or "").strip()
    link = str(event.get("link") or "")
    date = str(event.get("date") or "")
    time = str(event.get("time") or "")
    confidence_reasons = set(event.get("confidence_reasons") or [])

    weights = {
        "detail_page_fetched": 0.15,
        "title_match": 0.20,
        "valid_date": 0.20,
        "valid_time": 0.15,
        "event_specific_link": 0.10,
        "structured_event_data": 0.15,
        "venue_match": 0.10,
    }
    for reason, weight in weights.items():
        if reason in confidence_reasons:
            score += weight
            reasons.append(reason)

    if not title:
        score -= 0.50
        reasons.append("missing_title")
    if date and "valid_date" not in confidence_reasons:
        score -= 0.30
        reasons.append("invalid_date")
    if link and "event_specific_link" not in confidence_reasons:
        score -= 0.35
        reasons.append("non_event_link")
    if not date and not time and link:
        reasons.append("incomplete_but_identified")
    if event.get("navigation_candidate"):
        score -= 0.60
        reasons.append("navigation_candidate")

    score = max(0.0, min(1.0, score))
    if "navigation_candidate" in reasons or (score < 0.45 and not link):
        status = "rejected"
    elif score >= 0.90:
        status = "approved"
    else:
        status = "pending"
    return ConfidenceResult(round(score, 4), reasons, status)


def apply_confidence(event: dict[str, Any]) -> dict[str, Any]:
    result = score_event(event)
    event["confidence_score"] = result.score
    event["confidence_reasons"] = result.reasons
    event["review_status"] = result.status
    return event
from __future__ import annotations

from typing import Any


def normalize_confidence(value: Any) -> float:
    """Return confidence on the public 0.0-1.0 scale, accepting legacy percentages."""
    try:
        score = float(value)
    except (TypeError, ValueError):
        return 0.0
    if score > 1.0:
        score /= 100.0
    return min(1.0, max(0.0, score))

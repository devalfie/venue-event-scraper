from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent
DEFAULT_OUTPUT_DIR = ROOT_DIR / "data"


@dataclass(frozen=True)
class Settings:
    root_dir: Path
    output_dir: Path
    scraper_concurrency: int
    scrape_interval_hours: float
    max_data_age_hours: float
    enable_review_queue: bool
    review_auto_approve_score_min: float
    review_pending_score_min: float
    api_key: str | None
    api_host: str
    api_port: int


def _get_env(name: str, default: Any, *, cast: type | None = None) -> Any:
    raw_value = os.getenv(name)
    if raw_value is None:
        return default
    if cast is None:
        return raw_value
    if cast is bool:
        return raw_value.lower() in {"1", "true", "yes", "on"}
    return cast(raw_value)


def _coerce_path(value: str, fallback: Path) -> Path:
    candidate = Path(value).expanduser()
    if candidate.is_absolute():
        return candidate
    return (fallback / candidate).resolve()


def _validate_positive_int(value: int, name: str) -> int:
    if value <= 0:
        raise ValueError(f"{name} must be a positive integer")
    return value


def _validate_positive_float(value: float, name: str) -> float:
    if value <= 0:
        raise ValueError(f"{name} must be a positive number")
    return value


def get_settings() -> Settings:
    root_dir = _coerce_path(_get_env("PROJECT_ROOT", str(ROOT_DIR), cast=str), ROOT_DIR)
    output_dir = _coerce_path(_get_env("OUTPUT_DIR", str(root_dir / "data"), cast=str), root_dir)
    scraper_concurrency = _validate_positive_int(_get_env("SCRAPER_CONCURRENCY", 8, cast=int), "SCRAPER_CONCURRENCY")
    scrape_interval_hours = _validate_positive_float(_get_env("SCRAPE_INTERVAL_HOURS", 6.0, cast=float), "SCRAPE_INTERVAL_HOURS")
    max_data_age_hours = _validate_positive_float(_get_env("MAX_DATA_AGE_HOURS", 24.0, cast=float), "MAX_DATA_AGE_HOURS")
    api_port = _validate_positive_int(_get_env("API_PORT", 8000, cast=int), "API_PORT")

    api_key = _get_env("API_KEY", None, cast=str)
    api_host = _get_env("API_HOST", "127.0.0.1", cast=str)
    if isinstance(api_key, str) and not api_key.strip():
        api_key = None
    if isinstance(api_host, str) and not api_host.strip():
        api_host = "127.0.0.1"

    return Settings(
        root_dir=root_dir,
        output_dir=output_dir,
        scraper_concurrency=scraper_concurrency,
        scrape_interval_hours=scrape_interval_hours,
        max_data_age_hours=max_data_age_hours,
        enable_review_queue=_get_env("ENABLE_REVIEW_QUEUE", True, cast=bool),
        review_auto_approve_score_min=_get_env("REVIEW_AUTO_APPROVE_SCORE_MIN", 0.75, cast=float),
        review_pending_score_min=_get_env("REVIEW_PENDING_SCORE_MIN", 0.40, cast=float),
        api_key=api_key,
        api_host=api_host,
        api_port=api_port,
    )


def configure_logging(level: str | None = None, logger_name: str = "venue_scraper") -> logging.Logger:
    configured_level = (level or os.getenv("LOG_LEVEL", "INFO")).upper()
    logger = logging.getLogger(logger_name)
    logger.setLevel(getattr(logging, configured_level, logging.INFO))
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        logger.addHandler(handler)
    logger.propagate = False
    return logger


LOGGER = configure_logging()
SETTINGS = get_settings()

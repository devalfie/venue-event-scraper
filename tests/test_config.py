import logging
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from config import configure_logging, get_settings


def test_get_settings_uses_environment_overrides(monkeypatch):
    monkeypatch.setenv("OUTPUT_DIR", "/tmp/custom-data")
    monkeypatch.setenv("SCRAPER_CONCURRENCY", "12")
    monkeypatch.setenv("SCRAPE_INTERVAL_HOURS", "3.5")
    monkeypatch.setenv("API_KEY", "secret")
    monkeypatch.setenv("API_HOST", "0.0.0.0")
    monkeypatch.setenv("API_PORT", "9000")

    settings = get_settings()

    assert settings.output_dir.is_absolute()
    assert "custom-data" in str(settings.output_dir)
    assert settings.scraper_concurrency == 12
    assert settings.scrape_interval_hours == 3.5
    assert settings.api_key == "secret"
    assert settings.api_host == "0.0.0.0"
    assert settings.api_port == 9000


def test_get_settings_normalizes_blank_security_values(monkeypatch):
    monkeypatch.setenv("API_KEY", "   ")
    monkeypatch.setenv("API_HOST", "   ")

    settings = get_settings()

    assert settings.api_key is None
    assert settings.api_host == "127.0.0.1"


def test_configure_logging_sets_logger_level():
    logger = configure_logging(level="DEBUG")
    assert logger.level == logging.DEBUG


def test_get_settings_rejects_invalid_port(monkeypatch):
    monkeypatch.setenv("API_PORT", "not-a-port")

    with pytest.raises(ValueError):
        get_settings()

from __future__ import annotations

import json
import hashlib
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


DATABASE_FILENAME = "venue_events.db"


def database_path(output_dir: str | Path | None = None) -> Path:
    directory = Path(output_dir) if output_dir is not None else Path(__file__).resolve().parent.parent / "data"
    return directory / DATABASE_FILENAME


def _connect(output_dir: str | Path | None = None) -> sqlite3.Connection:
    path = database_path(output_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=5.0)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 5000")
    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute("PRAGMA synchronous = NORMAL")
    return connection


@contextmanager
def _connection(output_dir: str | Path | None = None):
    connection = _connect(output_dir)
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def initialize_database(output_dir: str | Path | None = None) -> None:
    path = database_path(output_dir)
    is_new_database = not path.exists()
    with _connection(output_dir) as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS events (
                event_id TEXT PRIMARY KEY,
                event_json TEXT NOT NULL,
                review_status TEXT,
                updated_at TEXT NOT NULL,
                confidence_score REAL,
                confidence_reasons TEXT,
                extraction_method TEXT,
                date_source TEXT,
                time_source TEXT,
                title_source TEXT,
                detail_page_fetched INTEGER NOT NULL DEFAULT 0,
                detail_page_status INTEGER,
                detail_page_hash TEXT,
                enrichment_attempts INTEGER NOT NULL DEFAULT 0,
                last_enrichment_attempt TEXT,
                recovery_status TEXT,
                rejection_reason TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_events_date ON events(json_extract(event_json, '$.date'));
            CREATE INDEX IF NOT EXISTS idx_events_venue ON events(json_extract(event_json, '$.venue'));
            CREATE INDEX IF NOT EXISTS idx_events_review_status ON events(review_status);
            CREATE INDEX IF NOT EXISTS idx_events_confidence ON events(confidence_score);
            CREATE TABLE IF NOT EXISTS scrape_runs (
                run_id TEXT PRIMARY KEY,
                run_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS review_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id TEXT NOT NULL,
                entry_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS page_cache (
                url TEXT PRIMARY KEY,
                html TEXT NOT NULL,
                status_code INTEGER,
                content_hash TEXT NOT NULL,
                fetched_at TEXT NOT NULL,
                parser_version TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_page_cache_parser_version ON page_cache(parser_version);
            CREATE INDEX IF NOT EXISTS idx_review_history_event_id ON review_history(event_id);
            """
        )
        existing_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(events)").fetchall()
        }
        migration_columns = {
            "confidence_score": "REAL",
            "confidence_reasons": "TEXT",
            "extraction_method": "TEXT",
            "date_source": "TEXT",
            "time_source": "TEXT",
            "title_source": "TEXT",
            "detail_page_fetched": "INTEGER NOT NULL DEFAULT 0",
            "detail_page_status": "INTEGER",
            "detail_page_hash": "TEXT",
            "enrichment_attempts": "INTEGER NOT NULL DEFAULT 0",
            "last_enrichment_attempt": "TEXT",
            "recovery_status": "TEXT",
            "rejection_reason": "TEXT",
        }
        for column, definition in migration_columns.items():
            if column not in existing_columns:
                connection.execute(f"ALTER TABLE events ADD COLUMN {column} {definition}")
        if is_new_database:
            legacy_events_path = path.parent / "venue_events.json"
            if legacy_events_path.exists():
                try:
                    legacy_events = json.loads(legacy_events_path.read_text(encoding="utf-8"))
                except (OSError, ValueError, TypeError):
                    legacy_events = []
                if isinstance(legacy_events, list):
                    timestamp = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
                    connection.executemany(
                        "INSERT OR IGNORE INTO events(event_id, event_json, review_status, updated_at) VALUES (?, ?, ?, ?)",
                        [
                            (str(event["event_id"]), json.dumps(event, ensure_ascii=False), event.get("review_status"), timestamp)
                            for event in legacy_events
                            if isinstance(event, dict) and event.get("event_id")
                        ],
                    )
            legacy_metadata_path = path.parent / "scrape_metadata.json"
            if legacy_metadata_path.exists():
                try:
                    legacy_metadata = json.loads(legacy_metadata_path.read_text(encoding="utf-8"))
                except (OSError, ValueError, TypeError):
                    legacy_metadata = {}
                if isinstance(legacy_metadata, dict) and legacy_metadata.get("run_id") and legacy_metadata.get("last_scraped"):
                    connection.execute(
                        "INSERT OR IGNORE INTO scrape_runs(run_id, run_json, created_at) VALUES (?, ?, ?)",
                        (str(legacy_metadata["run_id"]), json.dumps(legacy_metadata, ensure_ascii=False), legacy_metadata["last_scraped"]),
                    )


def replace_events(events: Iterable[dict[str, Any]], output_dir: str | Path | None = None) -> None:
    timestamp = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    initialize_database(output_dir)
    with _connection(output_dir) as connection:
        connection.execute("DELETE FROM events")
        connection.executemany(
            """
            INSERT INTO events(
                event_id, event_json, review_status, updated_at,
                confidence_score, confidence_reasons, extraction_method,
                date_source, time_source, title_source, detail_page_fetched,
                detail_page_status, detail_page_hash, enrichment_attempts,
                last_enrichment_attempt, recovery_status, rejection_reason
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    str(event["event_id"]),
                    json.dumps(event, ensure_ascii=False),
                    event.get("review_status"),
                    timestamp,
                    event.get("confidence_score"),
                    json.dumps(event.get("confidence_reasons", []), ensure_ascii=False),
                    event.get("extraction_method"),
                    event.get("date_source"),
                    event.get("time_source"),
                    event.get("title_source"),
                    int(bool(event.get("detail_page_fetched"))),
                    event.get("detail_page_status"),
                    event.get("detail_page_hash"),
                    int(event.get("enrichment_attempts", 0)),
                    event.get("last_enrichment_attempt"),
                    event.get("recovery_status"),
                    event.get("rejection_reason"),
                )
                for event in events
            ],
        )


def get_events(output_dir: str | Path | None = None) -> list[dict[str, Any]]:
    initialize_database(output_dir)
    with _connection(output_dir) as connection:
        rows = connection.execute("SELECT event_json FROM events ORDER BY rowid").fetchall()
    return [json.loads(row["event_json"]) for row in rows]


def get_event_counts_by_venue(output_dir: str | Path | None = None) -> list[dict[str, Any]]:
    """Return venue event counts without loading event JSON into Python."""
    initialize_database(output_dir)
    with _connection(output_dir) as connection:
        rows = connection.execute(
            """
            SELECT json_extract(event_json, '$.venue') AS venue, COUNT(*) AS event_count
            FROM events
            WHERE NULLIF(TRIM(json_extract(event_json, '$.venue')), '') IS NOT NULL
            GROUP BY json_extract(event_json, '$.venue')
            ORDER BY venue COLLATE NOCASE
            """
        ).fetchall()
    return [{"venue": row["venue"], "event_count": row["event_count"]} for row in rows]


def get_review_items(output_dir: str | Path | None = None) -> list[dict[str, Any]]:
    initialize_database(output_dir)
    with _connection(output_dir) as connection:
        rows = connection.execute(
            "SELECT event_json FROM events WHERE review_status = ? ORDER BY rowid",
            ("pending",),
        ).fetchall()
    return [json.loads(row["event_json"]) for row in rows]


def update_event(event: dict[str, Any], output_dir: str | Path | None = None) -> None:
    timestamp = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    initialize_database(output_dir)
    with _connection(output_dir) as connection:
        connection.execute(
            """
            UPDATE events SET event_json = ?, review_status = ?, updated_at = ?,
                confidence_score = ?, confidence_reasons = ?, extraction_method = ?,
                date_source = ?, time_source = ?, title_source = ?,
                detail_page_fetched = ?, detail_page_status = ?, detail_page_hash = ?,
                enrichment_attempts = ?, last_enrichment_attempt = ?,
                recovery_status = ?, rejection_reason = ?
            WHERE event_id = ?
            """,
            (
                json.dumps(event, ensure_ascii=False),
                event.get("review_status"),
                timestamp,
                event.get("confidence_score"),
                json.dumps(event.get("confidence_reasons", []), ensure_ascii=False),
                event.get("extraction_method"),
                event.get("date_source"),
                event.get("time_source"),
                event.get("title_source"),
                int(bool(event.get("detail_page_fetched"))),
                event.get("detail_page_status"),
                event.get("detail_page_hash"),
                int(event.get("enrichment_attempts", 0)),
                event.get("last_enrichment_attempt"),
                event.get("recovery_status"),
                event.get("rejection_reason"),
                event["event_id"],
            ),
        )


def append_review_history(entry: dict[str, Any], output_dir: str | Path | None = None) -> None:
    timestamp = entry.get("timestamp") or datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    entry_with_timestamp = {**entry, "timestamp": timestamp}
    initialize_database(output_dir)
    with _connection(output_dir) as connection:
        connection.execute(
            "INSERT INTO review_history(event_id, entry_json, created_at) VALUES (?, ?, ?)",
            (str(entry.get("event_id", "")), json.dumps(entry_with_timestamp, ensure_ascii=False), timestamp),
        )


def record_scrape_run(run: dict[str, Any], output_dir: str | Path | None = None) -> None:
    initialize_database(output_dir)
    with _connection(output_dir) as connection:
        connection.execute(
            "INSERT INTO scrape_runs(run_id, run_json, created_at) VALUES (?, ?, ?)",
            (str(run["run_id"]), json.dumps(run, ensure_ascii=False), run["last_scraped"]),
        )


def get_latest_scrape_run(output_dir: str | Path | None = None) -> dict[str, Any]:
    initialize_database(output_dir)
    with _connection(output_dir) as connection:
        row = connection.execute("SELECT run_json FROM scrape_runs ORDER BY created_at DESC LIMIT 1").fetchone()
    return json.loads(row["run_json"]) if row else {}


def get_cached_page(
    url: str,
    output_dir: str | Path | None = None,
    *,
    parser_version: str,
) -> dict[str, Any] | None:
    initialize_database(output_dir)
    with _connection(output_dir) as connection:
        row = connection.execute(
            "SELECT url, html, status_code, content_hash, fetched_at, parser_version FROM page_cache WHERE url = ? AND parser_version = ?",
            (url, parser_version),
        ).fetchone()
    return dict(row) if row else None


def save_cached_page(
    url: str,
    html: str,
    output_dir: str | Path | None = None,
    *,
    status_code: int | None = None,
    parser_version: str,
) -> str:
    fetched_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    content_hash = hashlib.sha256(html.encode("utf-8", errors="replace")).hexdigest()
    initialize_database(output_dir)
    with _connection(output_dir) as connection:
        connection.execute(
            """
            INSERT INTO page_cache(url, html, status_code, content_hash, fetched_at, parser_version)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(url) DO UPDATE SET
                html = excluded.html,
                status_code = excluded.status_code,
                content_hash = excluded.content_hash,
                fetched_at = excluded.fetched_at,
                parser_version = excluded.parser_version
            """,
            (url, html, status_code, content_hash, fetched_at, parser_version),
        )
    return content_hash
"""Recover rejected events from their event detail pages."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scraper.recovery import recover_rejected_events


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Enrich rejected SQLite events from their detail pages"
    )
    parser.add_argument("--timeout", type=int, default=20, help="Detail-page timeout in seconds")
    parser.add_argument("--limit", type=int, help="Maximum rejected events to inspect")
    parser.add_argument("--dry-run", action="store_true", help="Report recoveries without updating SQLite")
    args = parser.parse_args(argv)

    stats = recover_rejected_events(
        ROOT / "data",
        timeout=args.timeout,
        limit=args.limit,
        dry_run=args.dry_run,
    )
    print(json.dumps(stats, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

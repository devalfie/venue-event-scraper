"""Install project dependencies for the scraper, API, or both.

Change INSTALL_MODE below for the default behavior, or override it with
--mode when running the script.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path


# Supported values: "all", "scraper", or "api".
INSTALL_MODE = "all"

PACKAGE_GROUPS = {
    "scraper": [
        "requests>=2.32.0",
        "beautifulsoup4>=4.12.0",
        "playwright>=1.35.0",
        "aiohttp>=3.8.0",
    ],
    "api": [
        "fastapi>=0.110.0",
        "anyio>=3.6.2,<4.0.0",
        "uvicorn[standard]>=0.23.0",
    ],
    "testing": [
        "pytest>=8.0.0",
    ],
}
VALID_MODES = {"all", "scraper", "api"}


def _packages_for_mode(mode: str) -> list[str]:
    if mode not in VALID_MODES:
        raise ValueError(f"Unsupported mode: {mode}. Choose all, scraper, or api.")
    if mode == "all":
        return [package for group in PACKAGE_GROUPS.values() for package in group]
    return list(PACKAGE_GROUPS[mode])


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Install Venue Data Scraper dependencies")
    parser.add_argument(
        "--mode",
        choices=sorted(VALID_MODES),
        default=INSTALL_MODE,
        help="Dependency group to install; defaults to INSTALL_MODE",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the selected packages without installing them",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    project_dir = Path(__file__).resolve().parents[1]
    args = build_parser().parse_args(argv)
    packages = _packages_for_mode(args.mode)

    print(f"Install mode: {args.mode}")
    print("Packages:")
    for package in packages:
        print(f"- {package}")

    if args.dry_run:
        return 0

    subprocess.check_call(
        [sys.executable, "-m", "pip", "install", *packages],
        cwd=project_dir,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

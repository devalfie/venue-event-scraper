"""Run the SQLite HTML review view without starting the FastAPI service."""

from __future__ import annotations

import argparse
import json
import mimetypes
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
HTML_DIR = DATA_DIR / "htmlview"

sys.path.insert(0, str(ROOT))
from scraper.database import get_events, get_latest_scrape_run
from scraper.review_queue import apply_review_action, load_review_queue


class ViewerHandler(BaseHTTPRequestHandler):
    def _send_json(self, payload: object, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path) -> None:
        if not path.is_file() or HTML_DIR not in path.parents:
            self.send_error(404)
            return
        body = path.read_bytes()
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path in {"/", "/index.html"}:
            self._send_file(HTML_DIR / "index.html")
        elif parsed.path in {"/styles.css", "/app.js"}:
            self._send_file(HTML_DIR / parsed.path.lstrip("/"))
        elif parsed.path == "/events":
            events = get_events(DATA_DIR)
            query = parse_qs(parsed.query)
            status = query.get("review_status", [""])[0]
            search = query.get("search", [""])[0].lower()
            if status:
                events = [event for event in events if event.get("review_status") == status]
            if search:
                events = [
                    event for event in events
                    if search in " ".join(
                        str(event.get(field, ""))
                        for field in ("title", "venue", "link", "source_url")
                    ).lower()
                ]
            self._send_json(events)
        elif parsed.path == "/health":
            metadata = get_latest_scrape_run(DATA_DIR)
            events = get_events(DATA_DIR)
            self._send_json({**metadata, "data_available": bool(events), "event_count": len(events)})
        elif parsed.path == "/review-queue":
            self._send_json(load_review_queue(DATA_DIR))
        else:
            self.send_error(404)

    def do_POST(self) -> None:
        parts = [part for part in urlparse(self.path).path.split("/") if part]
        if len(parts) != 3 or parts[0] != "review-queue":
            self.send_error(404)
            return
        try:
            result = apply_review_action(parts[1], parts[2], reviewer="local-viewer", output_dir=DATA_DIR)
            self._send_json(result)
        except ValueError as exc:
            self._send_json({"error": str(exc)}, status=404)

    def log_message(self, format: str, *args: object) -> None:
        print(format % args)


def main() -> None:
    parser = argparse.ArgumentParser(description="Serve the local SQLite HTML review view")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), ViewerHandler)
    print(f"Local review view: http://{args.host}:{args.port}/")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Stopping local review view")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()

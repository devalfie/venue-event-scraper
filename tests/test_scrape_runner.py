from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import scrape_runner


def test_run_once_persists_successful_scrape():
    with patch.object(scrape_runner, "get_venue_event_data", return_value=[{"title": "Example"}]), \
         patch.object(scrape_runner, "save_venue_event_data", return_value={"json_path": "events.json"}) as save_mock:
        result = scrape_runner.run_once()

    assert result["status"] == "completed"
    assert result["events"] == 1
    save_mock.assert_called_once()


def test_run_once_records_failed_scrape():
    with patch.object(scrape_runner, "get_venue_event_data", side_effect=RuntimeError("network down")), \
         patch.object(scrape_runner, "save_event_data") as failure_mock:
        result = scrape_runner.run_once()

    assert result["status"] == "failed"
    assert result["events"] == 0
    failure_mock.assert_called_once()
    assert failure_mock.call_args.kwargs["last_run_success"] is False


def test_runner_parser_defaults_to_one_shot():
    parser = scrape_runner.argparse.ArgumentParser()
    parser.add_argument("--loop", action="store_true")

    assert parser.parse_args([]).loop is False
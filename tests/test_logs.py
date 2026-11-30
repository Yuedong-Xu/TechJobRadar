"""Prove log lines are JSON and carry run_id, source and company, whichever module logs them."""

import io
import json
import logging
from pathlib import Path
from typing import Any

from techjobradar.ops.logs import json_logging, log_context


def lines(stream: io.StringIO) -> list[dict[str, Any]]:
    """Parse every line written to stream; each one must be valid JSON."""
    return [json.loads(line) for line in stream.getvalue().splitlines()]


def test_each_log_line_is_json_with_the_run_id() -> None:
    stream = io.StringIO()
    with json_logging("20261130T150102Z", stream):
        logging.getLogger("techjobradar.cli").info(
            "fetched", extra={"status": "success", "jobs": 3, "path": Path("data/raw/x.json.gz")}
        )

    [line] = lines(stream)
    assert line["run_id"] == "20261130T150102Z"
    assert line["level"] == "INFO"
    assert line["logger"] == "techjobradar.cli"
    assert line["message"] == "fetched"
    assert (line["status"], line["jobs"], line["path"]) == ("success", 3, "data/raw/x.json.gz")
    assert line["time"].endswith("+00:00")  # UTC


def test_log_context_tags_lines_from_any_module() -> None:
    stream = io.StringIO()
    retry_logger = logging.getLogger("techjobradar.connectors.http_client")
    with json_logging("RUN", stream):
        with log_context(source="greenhouse", company="Stripe"):
            retry_logger.warning("Retrying https://example.test in 1.0 s after HTTP 503")
        retry_logger.warning("outside the context block")

    inside, outside = lines(stream)
    assert (inside["source"], inside["company"]) == ("greenhouse", "Stripe")
    assert "source" not in outside
    assert "company" not in outside


def test_the_previous_logging_setup_comes_back_after_the_block() -> None:
    root = logging.getLogger()
    handlers_before, level_before = root.handlers[:], root.level
    stream = io.StringIO()

    with json_logging("RUN", stream):
        logging.getLogger("techjobradar").warning("inside")
    logging.getLogger("techjobradar").warning("after")

    assert [line["message"] for line in lines(stream)] == ["inside"]
    assert root.handlers == handlers_before
    assert root.level == level_before


def test_an_exception_is_logged_with_its_traceback() -> None:
    stream = io.StringIO()
    with json_logging("RUN", stream):
        try:
            raise ValueError("bad payload")
        except ValueError:
            logging.getLogger("techjobradar").exception("could not save the raw file")

    [line] = lines(stream)
    assert line["level"] == "ERROR"
    assert "ValueError: bad payload" in line["exception"]

"""Save each fetch result to the raw landing zone: data/raw/<source>/<token>/<run_id>.json.gz.

Each file is an envelope: facts about the fetch (run, company, URL, status, time) plus the
API response exactly as it came, under "payload". Nothing is cleaned or dropped here
(CLAUDE.md: connectors land raw data). A failed fetch is saved too, without a payload, so
every run leaves a complete record. Files are gzip-compressed JSON; read one with
`gzcat <file> | jq`.
"""

import gzip
import json
from pathlib import Path
from typing import Any

from techjobradar.connectors.base import FetchResult

RAW_DIR = Path(__file__).resolve().parents[2] / "data" / "raw"


def raw_path(raw_dir: Path, result: FetchResult, run_id: str) -> Path:
    """Return where a fetch result is saved: <raw_dir>/<source>/<token>/<run_id>.json.gz."""
    return raw_dir / result.source / result.token / f"{run_id}.json.gz"


def envelope(result: FetchResult, run_id: str, company: str) -> dict[str, Any]:
    """Return the record saved for one fetch: facts about it, plus the untouched payload."""
    return {
        "run_id": run_id,
        "company": company,
        "source": result.source,
        "token": result.token,
        "url": result.url,
        "fetched_at": result.fetched_at.isoformat(),
        "status": result.status,
        "http_status": result.http_status,
        "job_count": result.job_count,
        "error": result.error,
        "payload": result.payload,
    }


def land(result: FetchResult, run_id: str, company: str, raw_dir: Path = RAW_DIR) -> Path:
    """Save a fetch result as gzip-compressed JSON and return the file's path.

    Raw files are never overwritten: every run has its own run_id, and writing the same
    file twice raises FileExistsError.
    """
    path = raw_path(raw_dir, result, run_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(envelope(result, run_id, company), ensure_ascii=False).encode("utf-8")
    with gzip.open(path, "xb") as file:  # "x": create a new file, fail if it exists
        file.write(data)
    return path


def read_landed(path: Path) -> dict[str, Any]:
    """Return the envelope saved in a landed file."""
    with gzip.open(path, "rb") as file:
        return json.loads(file.read())

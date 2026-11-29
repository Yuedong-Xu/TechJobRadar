"""Read and check the hand-written company lists: config/seeds.yaml and config/watchlist.yaml.

Every entry is checked on its own. Valid entries are returned, and every invalid one is
reported with the reason instead of being dropped silently (CLAUDE.md rule 8), so one
typo doesn't block the rest of the list. A file that can't be read at all raises
ConfigError.
"""

import textwrap
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, ValidationError

CONFIG_DIR = Path(__file__).resolve().parents[1] / "config"
SEEDS_FILE = CONFIG_DIR / "seeds.yaml"
WATCHLIST_FILE = CONFIG_DIR / "watchlist.yaml"

Source = Literal["greenhouse", "lever", "ashby"]

# Letters, digits, dots, underscores and hyphens: safe to put into a URL path as it is.
TOKEN_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._-]*$"


class ConfigError(Exception):
    """A config file is missing or can't be read at all."""


class Seed(BaseModel):
    """A company that discovery should look for."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    group: str
    name: str = Field(min_length=1)
    careers_url: HttpUrl | None = None


class WatchedBoard(BaseModel):
    """A job board that fetch polls on every run."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1)
    source: Source
    token: str = Field(pattern=TOKEN_PATTERN)


@dataclass(frozen=True)
class Problem:
    """An entry that was skipped: where it is in the file, the entry as written, and why."""

    where: str  # for example "group banks, entry 3"
    entry: Any
    reason: str


def load_seeds(path: Path = SEEDS_FILE) -> tuple[list[Seed], list[Problem]]:
    """Return the valid seeds in file order, and a Problem for each entry that was skipped."""
    groups = _read_section(path, "seeds", dict)
    seeds: list[Seed] = []
    problems: list[Problem] = []
    first_seen: dict[str, Seed] = {}  # lower-cased name -> the first seed with that name
    for group, entries in groups.items():
        if entries is None:
            continue  # an empty group
        if not isinstance(entries, list):
            problems.append(Problem(f"group {group}", entries, "a group must be a list"))
            continue
        for number, entry in enumerate(entries, start=1):
            where = f"group {group}, entry {number}"
            if isinstance(entry, str):
                fields = {"name": entry}
            elif isinstance(entry, dict):
                fields = entry
            else:
                problems.append(Problem(where, entry, _not_a_name(entry)))
                continue
            try:
                seed = Seed.model_validate({**fields, "group": str(group)})
            except ValidationError as error:
                problems.append(Problem(where, entry, _describe(error)))
                continue
            first = first_seen.get(seed.name.casefold())
            if first is not None:
                reason = f"duplicate of {first.name!r} in group {first.group}"
                problems.append(Problem(where, entry, reason))
                continue
            first_seen[seed.name.casefold()] = seed
            seeds.append(seed)
    return seeds, problems


def load_watchlist(path: Path = WATCHLIST_FILE) -> tuple[list[WatchedBoard], list[Problem]]:
    """Return the valid boards in file order, and a Problem for each entry that was skipped."""
    entries = _read_section(path, "companies", list)
    boards: list[WatchedBoard] = []
    problems: list[Problem] = []
    seen: set[tuple[str, str]] = set()  # (source, lower-cased token)
    for number, entry in enumerate(entries, start=1):
        where = f"entry {number}"
        try:
            board = WatchedBoard.model_validate(entry)
        except ValidationError as error:
            problems.append(Problem(where, entry, _describe(error)))
            continue
        key = (board.source, board.token.casefold())
        if key in seen:
            problems.append(Problem(where, entry, f"duplicate board {board.source}/{board.token}"))
            continue
        seen.add(key)
        boards.append(board)
    return boards, problems


def _read_section(path: Path, key: str, kind: type[dict] | type[list]) -> Any:
    """Return the top-level `key:` section of a YAML file, or raise ConfigError saying why not.

    An empty section counts as no entries.
    """
    example = path.with_name(f"{path.stem}.example.yaml").name
    if not path.exists():
        raise ConfigError(f"{path} not found. Create it from {example} in the same folder.")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        details = textwrap.indent(str(error), "  ")
        raise ConfigError(f"{path} is not valid YAML:\n{details}") from error
    if not isinstance(data, dict) or key not in data:
        raise ConfigError(f"{path} needs a top-level '{key}:' section, as in {example}.")
    section = data[key]
    if section is None:
        return kind()
    if not isinstance(section, kind):
        raise ConfigError(f"'{key}:' in {path} has the wrong shape; see {example}.")
    return section


def _describe(error: ValidationError) -> str:
    """Turn pydantic's errors into one line, such as "token: Field required"."""
    parts = []
    for item in error.errors():
        field = ".".join(str(part) for part in item["loc"])
        parts.append(f"{field}: {item['msg']}" if field else item["msg"])
    return "; ".join(parts)


def _not_a_name(entry: Any) -> str:
    """Explain an entry that YAML read as something other than text, such as True for Yes."""
    return (
        f"YAML read this entry as {type(entry).__name__} {entry!r}, not as a company name; "
        "put the name in quotes"
    )

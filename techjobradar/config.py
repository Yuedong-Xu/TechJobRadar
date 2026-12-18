"""Read and check the hand-written config files.

- The company lists, config/seeds.yaml and config/watchlist.yaml: every entry is checked on
  its own. Valid entries are returned, and every invalid one is reported with the reason
  instead of being dropped silently (CLAUDE.md rule 8), so one typo doesn't block the rest
  of the list.
- Discovery's settings, config/discovery.yaml (auto-approval rules, boards to ignore, lists
  to read): all or nothing. Any mistake raises ConfigError, so discovery never runs with
  settings that were only partly read.
- The alert rules, config/alerts.yaml: all or nothing too, so alerts never go out under
  rules that were only partly read.

A file that can't be read at all raises ConfigError.
"""

import textwrap
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, ValidationError, model_validator

CONFIG_DIR = Path(__file__).resolve().parents[1] / "config"
SEEDS_FILE = CONFIG_DIR / "seeds.yaml"
SEED_LINKS_FILE = CONFIG_DIR / "seed_links.txt"  # read by discovery/seed_lists.py
WATCHLIST_FILE = CONFIG_DIR / "watchlist.yaml"
DISCOVERY_FILE = CONFIG_DIR / "discovery.yaml"
ALERTS_FILE = CONFIG_DIR / "alerts.yaml"
# Written by `make discover` next to the watchlist; `make fetch` reads both.
AUTO_WATCHLIST_NAME = "watchlist.auto.yaml"

# The ATS boards plus "simplify", the SimplifyJobs lists (docs/sources.md).
Source = Literal["greenhouse", "lever", "ashby", "workable", "simplify"]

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


class IgnoredBoard(WatchedBoard):
    """A board discovery never approves automatically (config/discovery.yaml), and why.

    It is a watchlist line plus a reason, so a line from the candidates file can be pasted in.
    """

    reason: str = Field(min_length=1)


class AutoApproveRules(BaseModel):
    """What a candidate board needs to be tracked without review (PLAN §1.1)."""

    # strict: YAML already gives every value a type, so a value of the wrong type is a
    # mistake to report, not to convert. Lax mode would quietly turn
    # `min_canada_postings: yes` into 1.
    model_config = ConfigDict(extra="forbid", strict=True)

    # No defaults on purpose: config/discovery.yaml is the one place the rules are set.
    min_canada_postings: int = Field(ge=1)
    allow_guessed_tokens: bool


class SeedList(BaseModel):
    """A list discovery downloads: where to get it, and a name for the cached copy."""

    model_config = ConfigDict(extra="forbid", strict=True)

    # The name also names the cached download, data/discovery/lists/<name>.json.gz, so it
    # may hold only characters that can't point outside that folder (no "/" or "..").
    name: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*$")
    url: HttpUrl


class SimplifyList(SeedList):
    """A SimplifyJobs listings.json, whose postings link to job boards (docs/sources.md)."""


class YcOssList(SeedList):
    """The yc-oss list of hiring YC companies: names only, no job links (docs/sources.md)."""

    regions: list[str] = Field(min_length=1)  # keep companies tagged with any of these


# A phrase in the alert rules, such as "data engineer". Blank phrases are refused.
Phrase = Annotated[str, Field(min_length=1)]


class AlertPlaces(BaseModel):
    """Where a posting must be to match: at least one switch that is on must fit it."""

    model_config = ConfigDict(extra="forbid", strict=True)

    canada: bool  # anywhere in Canada, remote for Canada included
    ontario: bool  # names a place in Ontario
    remote_canada: bool  # remote and open to people in Canada
    remote_anywhere: bool  # remote, wherever it is open


class AlertRules(BaseModel):
    """Which new postings `make alert` sends (config/alerts.yaml, PLAN.md §4)."""

    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)

    # No defaults on purpose: config/alerts.yaml is the one place the rules are set.
    roles: list[Phrase] = Field(min_length=1)  # the title names one of these,
    levels: list[Phrase]  # and one of these (an empty list accepts every level),
    exclude: list[Phrase]  # and none of these;
    places: AlertPlaces  # and one place switched on fits the posting.

    @model_validator(mode="after")
    def _some_place_is_on(self) -> Self:
        """Refuse rules that could never match because every place is switched off."""
        if not any(self.places.model_dump().values()):
            raise ValueError("places: switch at least one on, or no posting can ever match")
        return self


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


def load_discovery_rules(path: Path = DISCOVERY_FILE) -> AutoApproveRules:
    """Return the auto-approval rules, or raise ConfigError on any mistake in them."""
    section = _read_section(path, "auto_approve", dict, example=False)
    try:
        return AutoApproveRules.model_validate(section)
    except ValidationError as error:
        raise ConfigError(f"'auto_approve:' in {path} is invalid: {_describe(error)}") from error


def load_ignored_boards(path: Path = DISCOVERY_FILE) -> list[IgnoredBoard]:
    """Return the boards never to approve automatically, or raise ConfigError on any mistake."""
    entries = _read_section(path, "ignored_boards", list, example=False)
    boards: list[IgnoredBoard] = []
    seen: set[tuple[str, str]] = set()  # (source, lower-cased token)
    for number, entry in enumerate(entries, start=1):
        try:
            board = IgnoredBoard.model_validate(entry)
        except ValidationError as error:
            message = f"'ignored_boards:' entry {number} in {path} is invalid: {_describe(error)}"
            raise ConfigError(message) from error
        key = (board.source, board.token.casefold())
        if key in seen:
            board_name = f"{board.source}/{board.token}"
            raise ConfigError(f"'ignored_boards:' in {path} lists {board_name} twice")
        seen.add(key)
        boards.append(board)
    return boards


def load_simplify_lists(path: Path = DISCOVERY_FILE) -> list[SimplifyList]:
    """Return the SimplifyJobs lists to read, or raise ConfigError on any mistake in them."""
    entries = _read_section(path, "simplify_lists", list, example=False)
    lists: list[SimplifyList] = []
    for number, entry in enumerate(entries, start=1):
        try:
            simplify_list = SimplifyList.model_validate(entry)
        except ValidationError as error:
            message = f"'simplify_lists:' entry {number} in {path} is invalid: {_describe(error)}"
            raise ConfigError(message) from error
        if any(other.name == simplify_list.name for other in lists):
            # Two lists with one name would overwrite each other's download.
            name = simplify_list.name
            raise ConfigError(f"'simplify_lists:' in {path} has two lists named {name!r}")
        lists.append(simplify_list)
    return lists


def load_yc_oss(path: Path = DISCOVERY_FILE) -> YcOssList:
    """Return where to get the yc-oss list and what to keep, or raise ConfigError on a mistake."""
    section = _read_section(path, "yc_oss", dict, example=False)
    try:
        return YcOssList.model_validate(section)
    except ValidationError as error:
        raise ConfigError(f"'yc_oss:' in {path} is invalid: {_describe(error)}") from error


def load_alert_rules(path: Path = ALERTS_FILE) -> AlertRules:
    """Return the alert rules, or raise ConfigError on any mistake in them."""
    data = _read_yaml(path)
    try:
        return AlertRules.model_validate(data)
    except ValidationError as error:
        raise ConfigError(f"{path} is invalid: {_describe(error)}") from error


def _read_yaml(path: Path, *, example: bool = True) -> Any:
    """Return what a YAML file holds, or raise ConfigError if it is missing or not valid YAML.

    example says whether the file has a committed .example.yaml to point to; a file that is
    itself committed, such as discovery.yaml, points to git instead.
    """
    if not path.exists():
        if example:
            fix = f"Create it from {_reference(path, example)} in the same folder."
        else:
            fix = f"It is part of the repo: restore it with `git restore config/{path.name}`."
        raise ConfigError(f"{path} not found. {fix}")
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        details = textwrap.indent(str(error), "  ")
        raise ConfigError(f"{path} is not valid YAML:\n{details}") from error


def _reference(path: Path, example: bool) -> str:
    """Name the file whose layout to follow: the .example.yaml, or the committed file itself."""
    if example:
        return path.with_name(f"{path.stem}.example.yaml").name
    return f"the committed {path.name}"


def _read_section(
    path: Path, key: str, kind: type[dict] | type[list], *, example: bool = True
) -> Any:
    """Return the top-level `key:` section of a YAML file, or raise ConfigError saying why not.

    An empty section counts as no entries. example is as for _read_yaml.
    """
    data = _read_yaml(path, example=example)
    reference = _reference(path, example)
    if not isinstance(data, dict) or key not in data:
        raise ConfigError(f"{path} needs a top-level '{key}:' section, as in {reference}.")
    section = data[key]
    if section is None:
        return kind()
    if not isinstance(section, kind):
        raise ConfigError(f"'{key}:' in {path} has the wrong shape; see {reference}.")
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

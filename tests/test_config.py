"""Prove the config loaders handle mistakes the way config.py promises.

The company lists keep every valid entry and report every invalid one with a reason.
Discovery's rules and the alert rules are all or nothing: any mistake raises ConfigError.

Each test writes a small YAML file to pytest's temporary folder (tmp_path), so the tests
never read your real, gitignored config files.
"""

import textwrap
from pathlib import Path

import pytest

from techjobradar.config import (
    CONFIG_DIR,
    DISCOVERY_FILE,
    AlertPlaces,
    AlertRules,
    AutoApproveRules,
    ConfigError,
    load_alert_rules,
    load_discovery_rules,
    load_ignored_boards,
    load_seeds,
    load_simplify_lists,
    load_watchlist,
    load_yc_oss,
)


def write_yaml(tmp_path: Path, text: str) -> Path:
    """Write text (indentation removed) to a YAML file in tmp_path and return its path."""
    path = tmp_path / "list.yaml"
    path.write_text(textwrap.dedent(text), encoding="utf-8")
    return path


def test_example_files_are_valid() -> None:
    seeds, seed_problems = load_seeds(CONFIG_DIR / "seeds.example.yaml")
    boards, board_problems = load_watchlist(CONFIG_DIR / "watchlist.example.yaml")

    assert [seed.name for seed in seeds] == ["Discord", "Palantir", "Linear"]
    assert [board.token for board in boards] == [
        "discord",
        "palantir",
        "linear",
        "New-Grad-Positions",
        "Summer2027-Internships",
    ]
    assert seed_problems == []
    assert board_problems == []


def test_a_seed_is_a_name_or_a_name_with_a_link(tmp_path: Path) -> None:
    path = write_yaml(
        tmp_path,
        """
        seeds:
          tech:
            - Acme Corp
            - name: Beta Labs
              careers_url: https://jobs.lever.co/betalabs
        """,
    )

    seeds, problems = load_seeds(path)

    assert problems == []
    assert [(seed.group, seed.name) for seed in seeds] == [
        ("tech", "Acme Corp"),
        ("tech", "Beta Labs"),
    ]
    assert seeds[0].careers_url is None
    assert str(seeds[1].careers_url) == "https://jobs.lever.co/betalabs"


def test_bad_seeds_are_reported_and_the_rest_kept(tmp_path: Path) -> None:
    path = write_yaml(
        tmp_path,
        """
        seeds:
          tech:
            - Acme Corp
            - Yes
            - Acme: Labs
            - name: Beta Labs
              careers_link: https://jobs.lever.co/betalabs
            - name: Gamma
              careers_url: not a link
            - ACME CORP
        """,
    )

    seeds, problems = load_seeds(path)

    assert [seed.name for seed in seeds] == ["Acme Corp"]
    reasons = {problem.where: problem.reason for problem in problems}
    assert reasons == {
        "group tech, entry 2": (
            "YAML read this entry as bool True, not as a company name; put the name in quotes"
        ),
        "group tech, entry 3": "name: Field required; Acme: Extra inputs are not permitted",
        "group tech, entry 4": "careers_link: Extra inputs are not permitted",
        "group tech, entry 5": (
            "careers_url: Input should be a valid URL, relative URL without a base"
        ),
        "group tech, entry 6": "duplicate of 'Acme Corp' in group tech",
    }


def test_bad_watchlist_entries_are_reported_and_the_rest_kept(tmp_path: Path) -> None:
    path = write_yaml(
        tmp_path,
        """
        companies:
          - {name: Acme Corp, source: greenhouse, token: acme}
          - {name: Beta Labs, source: workday, token: beta}
          - {name: Gamma, source: lever, token: gamma/jobs}
          - {name: Delta, source: ashby}
          - {name: Acme again, source: greenhouse, token: ACME}
        """,
    )

    boards, problems = load_watchlist(path)

    assert [(board.source, board.token) for board in boards] == [("greenhouse", "acme")]
    reasons = {problem.where: problem.reason for problem in problems}
    assert reasons == {
        "entry 2": (
            "source: Input should be 'greenhouse', 'lever', 'ashby', 'workable' or 'simplify'"
        ),
        "entry 3": "token: String should match pattern '^[A-Za-z0-9][A-Za-z0-9._-]*$'",
        "entry 4": "token: Field required",
        "entry 5": "duplicate board greenhouse/ACME",
    }


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("seeds:\n  tech: [Acme\n", "is not valid YAML"),
        ("companies:\n  - Acme\n", "needs a top-level 'seeds:' section"),
        ("seeds:\n  - Acme\n", "has the wrong shape"),
    ],
    ids=["broken_yaml", "wrong_section", "list_instead_of_groups"],
)
def test_unreadable_file_raises_config_error(tmp_path: Path, text: str, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        load_seeds(write_yaml(tmp_path, text))


def test_missing_file_says_how_to_create_it(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="Create it from watchlist.example.yaml"):
        load_watchlist(tmp_path / "watchlist.yaml")


def test_committed_discovery_settings_are_valid() -> None:
    # discovery.yaml is committed as it is, with no .example copy, so test the real file.
    # Each loader raises ConfigError if anything in its section is wrong.
    load_discovery_rules(DISCOVERY_FILE)
    load_ignored_boards(DISCOVERY_FILE)
    load_simplify_lists(DISCOVERY_FILE)
    load_yc_oss(DISCOVERY_FILE)


def test_discovery_rules_come_from_the_file(tmp_path: Path) -> None:
    # Values unlike the committed ones, to prove they are read and not defaults.
    path = write_yaml(
        tmp_path,
        """
        auto_approve:
          min_canada_postings: 3
          allow_guessed_tokens: true
        """,
    )

    rules = load_discovery_rules(path)

    assert rules == AutoApproveRules(min_canada_postings=3, allow_guessed_tokens=True)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (
            "auto_approve: {min_canada_postings: 0, allow_guessed_tokens: false}",
            "min_canada_postings: Input should be greater than or equal to 1",
        ),
        (
            "auto_approve: {min_canada_postings: yes, allow_guessed_tokens: false}",
            "min_canada_postings: Input should be a valid integer",
        ),
        (
            "auto_approve: {min_canada_postings: 1, allow_guessed_tokens: maybe}",
            "allow_guessed_tokens: Input should be a valid boolean",
        ),
        (
            "auto_approve: {min_canda_postings: 1, allow_guessed_tokens: false}",
            "min_canda_postings: Extra inputs are not permitted",
        ),
        (
            "auto_approve:",
            "min_canada_postings: Field required; allow_guessed_tokens: Field required",
        ),
        ("rules: {min_canada_postings: 1}", "needs a top-level 'auto_approve:' section"),
        ("auto_approve: [1, false]", "has the wrong shape"),
    ],
    ids=[
        "zero",
        "yes_is_not_a_number",
        "maybe_is_not_a_bool",
        "misspelt_field",
        "empty_section",
        "wrong_section",
        "list_instead_of_fields",
    ],
)
def test_any_mistake_in_discovery_rules_raises(tmp_path: Path, text: str, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        load_discovery_rules(write_yaml(tmp_path, text))


def test_missing_discovery_rules_say_to_restore_them(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="restore it with `git restore config/discovery.yaml`"):
        load_discovery_rules(tmp_path / "discovery.yaml")


def test_ignored_boards_come_from_the_file(tmp_path: Path) -> None:
    path = write_yaml(
        tmp_path,
        """
        ignored_boards:
          - {name: Agency, source: workable, token: agency-1, reason: a recruiter}
          - {name: Other, source: greenhouse, token: other, reason: posts for its clients}
        """,
    )

    boards = load_ignored_boards(path)

    assert [(b.name, b.source, b.token, b.reason) for b in boards] == [
        ("Agency", "workable", "agency-1", "a recruiter"),
        ("Other", "greenhouse", "other", "posts for its clients"),
    ]


def test_an_empty_ignore_list_ignores_nothing(tmp_path: Path) -> None:
    assert load_ignored_boards(write_yaml(tmp_path, "ignored_boards:\n")) == []


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (
            "ignored_boards: [{name: A, source: workable, token: a}]",
            r"entry 1 in .* is invalid: reason: Field required",
        ),
        (
            "ignored_boards: [{name: A, source: workable, token: a, reason: '  '}]",
            "reason: String should have at least 1 character",
        ),
        (
            "ignored_boards: [{name: A, source: indeed, token: a, reason: r}]",
            "source: Input should be",
        ),
        (
            "ignored_boards: [{name: A, source: workable, token: a, reason: r},"
            " {name: A, source: workable, token: A, reason: r}]",
            "lists workable/A twice",  # tokens match in any case, as everywhere else
        ),
        ("ignored_boards: {name: A}", "has the wrong shape"),
        ("auto_approve: {}", "needs a top-level 'ignored_boards:' section"),
    ],
    ids=[
        "no_reason",
        "blank_reason",
        "unknown_source",
        "same_board_twice",
        "not_a_list",
        "no_section",
    ],
)
def test_any_mistake_in_the_ignore_list_raises(tmp_path: Path, text: str, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        load_ignored_boards(write_yaml(tmp_path, text))


def test_simplify_lists_come_from_the_file(tmp_path: Path) -> None:
    path = write_yaml(
        tmp_path,
        """
        simplify_lists:
          - name: list-one
            url: https://example.org/one.json
          - name: list-two
            url: https://example.org/two.json
        """,
    )

    lists = load_simplify_lists(path)

    assert [(item.name, str(item.url)) for item in lists] == [
        ("list-one", "https://example.org/one.json"),
        ("list-two", "https://example.org/two.json"),
    ]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (
            "simplify_lists: [{name: ../lists, url: 'https://example.org/a.json'}]",
            "name: String should match pattern",
        ),
        ("simplify_lists: [{name: a, url: not a link}]", "url: Input should be a valid URL"),
        (
            "simplify_lists: [{name: a, url: 'https://example.org/a.json'}, {name: b}]",
            r"entry 2 in .* is invalid: url: Field required",
        ),
        (
            "simplify_lists: [{name: a, url: 'https://example.org/a.json', format: csv}]",
            "format: Extra inputs are not permitted",
        ),
        (
            "simplify_lists: [{name: a, url: 'https://example.org/a.json'},"
            " {name: a, url: 'https://example.org/b.json'}]",
            "two lists named 'a'",
        ),
        ("simplify_lists: {name: a}", "has the wrong shape"),
        ("auto_approve: {}", "needs a top-level 'simplify_lists:' section"),
    ],
    ids=[
        "name_with_a_path",
        "not_a_link",
        "second_entry_without_url",
        "unknown_field",
        "same_name_twice",
        "not_a_list",
        "no_section",
    ],
)
def test_any_mistake_in_simplify_lists_raises(tmp_path: Path, text: str, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        load_simplify_lists(write_yaml(tmp_path, text))


def test_yc_oss_settings_come_from_the_file(tmp_path: Path) -> None:
    path = write_yaml(
        tmp_path,
        """
        yc_oss:
          name: yc-test
          url: https://example.org/hiring.json
          regions: [Canada, Remote]
        """,
    )

    yc_oss = load_yc_oss(path)

    assert (yc_oss.name, str(yc_oss.url), yc_oss.regions) == (
        "yc-test",
        "https://example.org/hiring.json",
        ["Canada", "Remote"],
    )


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (
            "yc_oss: {name: yc, url: 'https://example.org/h.json', regions: []}",
            "regions: List should have at least 1 item",
        ),
        ("yc_oss: {name: yc, url: 'https://example.org/h.json'}", "regions: Field required"),
        (
            "yc_oss: {name: ../yc, url: 'https://example.org/h.json', regions: [Canada]}",
            "name: String should match pattern",
        ),
        ("auto_approve: {}", "needs a top-level 'yc_oss:' section"),
    ],
    ids=["no_regions", "regions_missing", "name_with_a_path", "no_section"],
)
def test_any_mistake_in_yc_oss_raises(tmp_path: Path, text: str, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        load_yc_oss(write_yaml(tmp_path, text))


# Alert rules: all or nothing, like discovery's.

PLACES = "places: {canada: false, ontario: true, remote_canada: true, remote_anywhere: false}"


def test_the_example_alert_rules_are_valid() -> None:
    rules = load_alert_rules(CONFIG_DIR / "alerts.example.yaml")

    assert "software engineer" in rules.roles
    assert rules.levels == []  # every level
    assert rules.places == AlertPlaces(
        canada=True, ontario=False, remote_canada=False, remote_anywhere=False
    )


def test_alert_rules_come_from_the_file(tmp_path: Path) -> None:
    path = write_yaml(
        tmp_path,
        f"""
        roles: ["  data engineer "]
        levels: [intern, co-op]
        exclude: []
        {PLACES}
        """,
    )

    rules = load_alert_rules(path)

    assert rules == AlertRules(
        roles=["data engineer"],  # spaces around a phrase are trimmed
        levels=["intern", "co-op"],
        exclude=[],
        places=AlertPlaces(canada=False, ontario=True, remote_canada=True, remote_anywhere=False),
    )


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (f"role: [x]\nlevels: []\nexclude: []\n{PLACES}", "role: Extra inputs are not permitted"),
        (f"roles: []\nlevels: []\nexclude: []\n{PLACES}", "roles: List should have at least 1"),
        (
            f"roles: ['  ']\nlevels: []\nexclude: []\n{PLACES}",
            "roles.0: String should have at least 1 character",
        ),
        (
            f"roles: [x]\nlevels: [no]\nexclude: []\n{PLACES}",
            "levels.0: Input should be a valid string",
        ),
        (f"roles: [x]\nlevels:\nexclude: []\n{PLACES}", "levels: Input should be a valid list"),
        (
            "roles: [x]\nlevels: []\nexclude: []\n"
            "places: {canada: false, ontario: true, remote_canada: true}",
            "places.remote_anywhere: Field required",
        ),
        (
            "roles: [x]\nlevels: []\nexclude: []\n"
            "places: {canada: false, ontario: false, remote_canada: false, remote_anywhere: false}",
            "switch at least one on",
        ),
        ("", "Input should be a valid dictionary"),
    ],
    ids=[
        "misspelt_key",
        "no_roles",
        "blank_phrase",
        "no_is_not_a_phrase",  # YAML reads a bare no as False
        "empty_levels_key",
        "missing_switch",
        "every_place_off",
        "empty_file",
    ],
)
def test_any_mistake_in_alert_rules_raises(tmp_path: Path, text: str, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        load_alert_rules(write_yaml(tmp_path, text))


def test_missing_alert_rules_say_how_to_create_them(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="Create it from alerts.example.yaml"):
        load_alert_rules(tmp_path / "alerts.yaml")

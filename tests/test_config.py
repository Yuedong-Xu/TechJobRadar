"""Prove the config loaders keep every valid entry and report every invalid one with a reason.

Each test writes a small YAML file to pytest's temporary folder (tmp_path), so the tests
never read your real, gitignored config files.
"""

import textwrap
from pathlib import Path

import pytest

from techjobradar.config import CONFIG_DIR, ConfigError, load_seeds, load_watchlist


def write_yaml(tmp_path: Path, text: str) -> Path:
    """Write text (indentation removed) to a YAML file in tmp_path and return its path."""
    path = tmp_path / "list.yaml"
    path.write_text(textwrap.dedent(text), encoding="utf-8")
    return path


def test_example_files_are_valid() -> None:
    seeds, seed_problems = load_seeds(CONFIG_DIR / "seeds.example.yaml")
    boards, board_problems = load_watchlist(CONFIG_DIR / "watchlist.example.yaml")

    assert [seed.name for seed in seeds] == ["Discord", "Palantir", "Linear"]
    assert [board.token for board in boards] == ["discord", "palantir", "linear"]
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
        "entry 2": "source: Input should be 'greenhouse', 'lever' or 'ashby'",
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

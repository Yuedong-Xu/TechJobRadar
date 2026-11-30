"""Prove merge_seeds probes each board or company once, in an order that is quick but polite."""

from techjobradar.config import Seed
from techjobradar.discovery.sources import merge_seeds


def linked(name: str, url: str) -> Seed:
    """A seed that carries a link to its board."""
    return Seed.model_validate({"group": "g", "name": name, "careers_url": url})


def named(name: str) -> Seed:
    """A name-only seed: discovery has to guess its board."""
    return Seed(group="g", name=name)


def test_a_board_named_by_several_sources_is_probed_once_under_the_first_name() -> None:
    merge = merge_seeds(
        [
            ("seed_links.txt", linked("cohere", "https://jobs.ashbyhq.com/cohere")),
            ("simplify-newgrad", linked("Cohere", "https://jobs.ashbyhq.com/Cohere/4f2e")),
        ],
        watched=set(),
    )

    assert [(m.seed.name, m.sources) for m in merge.to_probe] == [
        ("cohere", ["seed_links.txt", "simplify-newgrad"])
    ]


def test_name_only_seeds_merge_by_name() -> None:
    merge = merge_seeds([("seeds.yaml", named("Acme")), ("yc-oss", named("ACME"))], watched=set())

    assert [(m.seed.name, m.sources) for m in merge.to_probe] == [
        ("Acme", ["seeds.yaml", "yc-oss"])
    ]


def test_boards_already_watched_are_not_probed() -> None:
    merge = merge_seeds(
        [("seed_links.txt", linked("acme", "https://jobs.lever.co/Acme"))],
        watched={("lever", "acme")},
    )

    assert merge.to_probe == []
    assert [m.seed.name for m in merge.watched] == ["acme"]


def test_your_seeds_go_first_then_boards_take_turns_by_ats() -> None:
    sourced = [
        ("simplify-newgrad", linked("g1", "https://job-boards.greenhouse.io/g1")),
        ("simplify-newgrad", linked("g2", "https://job-boards.greenhouse.io/g2")),
        ("simplify-newgrad", linked("g3", "https://job-boards.greenhouse.io/g3")),
        ("simplify-newgrad", linked("l1", "https://jobs.lever.co/l1")),
        ("yc-oss", named("Yc Co")),
        ("simplify-intern", linked("a1", "https://jobs.ashbyhq.com/a1")),
        ("seeds.yaml", named("Mine")),
    ]

    order = [m.seed.name for m in merge_seeds(sourced, watched=set()).to_probe]

    # Greenhouse, Lever and Ashby take turns while each has boards left.
    assert order == ["Mine", "g1", "l1", "a1", "g2", "g3", "Yc Co"]

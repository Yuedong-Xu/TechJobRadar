"""Prove company names become clean words, and clean words become usable token guesses."""

import re

import pytest

from techjobradar.config import TOKEN_PATTERN
from techjobradar.discovery.tokens import candidate_tokens, name_words


@pytest.mark.parametrize(
    ("name", "words"),
    [
        ("Discord", ["discord"]),
        ("KOHO", ["koho"]),
        ("1Password", ["1password"]),
        ("Ontario Teachers' Pension Plan", ["ontario", "teachers", "pension", "plan"]),
        ("Ontario Teachers’ Pension Plan", ["ontario", "teachers", "pension", "plan"]),
        ("Québec Inc.", ["quebec", "inc"]),
        ("Johnson & Johnson", ["johnson", "johnson"]),
        ("!!!", []),
    ],
    ids=[
        "one_word",
        "upper_case",
        "starts_with_digit",
        "straight_apostrophe",
        "curly_apostrophe",
        "accent_and_dot",
        "ampersand",
        "no_letters",
    ],
)
def test_name_words(name: str, words: list[str]) -> None:
    assert name_words(name) == words


@pytest.mark.parametrize(
    ("name", "tokens"),
    [
        ("Discord", ["discord"]),
        ("National Bank of Canada", ["nationalbankofcanada", "national-bank-of-canada"]),
        (
            "Ontario Teachers' Pension Plan",
            ["ontarioteacherspensionplan", "ontario-teachers-pension-plan"],
        ),
        ("1Password", ["1password"]),
        ("!!!", []),
        ("", []),
    ],
)
def test_candidate_tokens(name: str, tokens: list[str]) -> None:
    assert candidate_tokens(name) == tokens


def test_every_guess_is_a_valid_token() -> None:
    names = ["AT&T", "Coca-Cola", "Ben & Jerry's", "Café Ünïcode", "  Spaced   Out  ", "3M"]
    for name in names:
        tokens = candidate_tokens(name)
        assert tokens, name
        assert len(tokens) == len(set(tokens)), name  # no duplicates
        for token in tokens:
            assert re.fullmatch(TOKEN_PATTERN, token), token

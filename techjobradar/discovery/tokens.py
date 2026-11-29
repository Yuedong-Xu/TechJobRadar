"""Guess the board tokens a company might use, from its name.

A board is usually named after the company: Discord's Greenhouse board is "discord".
A name with several words might be joined ("nationalbankofcanada") or hyphenated
("national-bank-of-canada"), so discovery tries a few guesses on each ATS.
"""

import re
import unicodedata


def name_words(name: str) -> list[str]:
    """Split a company name into lower-case words made of plain letters and digits.

    Accents and apostrophes are removed first, so "Ontario Teachers' Pension Plan" gives
    ["ontario", "teachers", "pension", "plan"] and "Québec" gives ["quebec"].
    """
    without_accents = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    without_apostrophes = without_accents.replace("'", "")
    return re.findall(r"[a-z0-9]+", without_apostrophes.lower())


def candidate_tokens(name: str) -> list[str]:
    """Return the board tokens worth trying for a company name, most likely first.

    Every token is lower-case letters and digits, maybe joined by hyphens, and the list
    has no duplicates. For example, "National Bank of Canada" gives
    ["nationalbankofcanada", "national-bank-of-canada"] and "Discord" gives ["discord"].
    A name with no letters or digits gives an empty list.
    """
    words = name_words(name)
    tokens = []
    for token in ["".join(words), "-".join(words)]:
        if token and token not in tokens:
            tokens.append(token)
    return tokens

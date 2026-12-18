"""Read when an internship starts and how long it lasts, from its title and description.

Two facts for the intern market analysis (PLAN.md Step 9), judged at load like the location
facts, because the description isn't stored. Both are pure functions of text, so tests can
feed them real phrases.

- start_term(): "Summer 2027". Canadian co-op terms run Winter (January to April), Summer (May
  to August) and Fall (September to December), so a start month maps to a term too.
- duration_months(): 4, 8, 12 or 16, the usual co-op lengths.

The rules were checked against the 174 intern and co-op postings in Canada in the local data
(2026-12-18): 60 had a term and 38 a duration. Phrases that misled a first version are tests
now: "in the past 12 months" (not a duration), "graduating in spring/summer 2028" (not a start).
"""

import re
from collections.abc import Iterable

# The words that make a title an internship or co-op. The same list as mart.open_jobs'
# is_intern_coop (sql/migrations/0008), which a test keeps in step. Terms and durations are read
# only for these postings: they mean nothing for a full-time job ("a 12-month contract"), and
# reading every description made each load about 20 seconds slower (2026-12-18).
INTERN_PHRASES = (
    "intern", "interns", "internship", "internships", "co-op", "coop", "co op", "student",
    "stagiaire",
)  # fmt: skip
_INTERN_TITLE = re.compile(
    r"(?<!\w)(?:" + "|".join(re.escape(phrase) for phrase in INTERN_PHRASES) + r")(?!\w)",
    re.IGNORECASE,
)


def is_internship(title: str) -> bool:
    """Return True if a title names an internship or co-op, as a whole word in any case."""
    return bool(_INTERN_TITLE.search(title))


_SEASON = {
    "winter": "Winter",
    "spring": "Spring",
    "summer": "Summer",
    "fall": "Fall",
    "autumn": "Fall",
}
# Co-op terms by start month: January to April is Winter, May to August Summer, the rest Fall.
_TERM_OF_MONTH = {
    **dict.fromkeys(range(1, 5), "Winter"),
    **dict.fromkeys(range(5, 9), "Summer"),
    **dict.fromkeys(range(9, 13), "Fall"),
}
_MONTHS = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}

# "Summer 2027", "summer of 2027", "Winter '27", "Fall/Winter 2026" (the first season counts).
_SEASON_YEAR = re.compile(
    r"(?<!\w)(winter|spring|summer|fall|autumn)(?:\s*/\s*(?:winter|spring|summer|fall|autumn))?"
    r"\s*(?:term\s*)?(?:of\s*)?'?(20\d\d|\d\d)(?!\w)",
    re.IGNORECASE,
)
# A start month and year: "starting in January 2027", "Start Date: May 2027", "beginning Jan
# 2027", "from January to April 2027" (the first month is the start).
_START_MONTH = re.compile(
    r"(?<!\w)(?:start(?:s|ing)?(?:\s+date)?|beginning|from)\W{0,3}(?:in\s+|on\s+)?"
    r"(" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + r")\.?"
    r"(?:\s+(?:or|to|-|–)\s+\w+)?\s+(20\d\d)(?!\w)",
    re.IGNORECASE,
)
_GRADUATION = re.compile(r"graduat\w*\W+(?:\w+\W+){0,6}$", re.IGNORECASE)

_LENGTH = r"(4|8|12|16|four|eight|twelve|sixteen)"
_WORDS = {"four": 4, "eight": 8, "twelve": 12, "sixteen": 16}
# A duration with words that make it the internship's: "8-month co-op term", "Duration: 8
# months", "for 4 months", "a 4 month assignment". A range ("4 to 8", "8 or 12", "4-16")
# counts as its first number.
_DURATION = re.compile(
    rf"(?:duration\W{{0,3}}|term length\W{{0,3}}|\bfor\s+|\b(?:an?|the)\s+)?(?<!\w){_LENGTH}"
    rf"(?:\s*(?:-|–|to|or)\s*{_LENGTH})?[\s-]*(?:month|mo)s?(?!\w)"
    # The context word may follow a second length ("4-month and 8-month contracts") or up to
    # two other words ("8-month applied research internship"), but never "of" or "experience":
    # "12 months of relevant internship experience" is a requirement, not the length.
    r"(?P<after>(?:\s+(?:and|or)\s+\d+[\s-]*(?:month|mo)s?)?"
    r"(?:\s+(?!of\b|experience\b)[\w'’-]+){0,2}?"
    r"\s+(?:co-?op|term|internship|position|assignment|contract|placement|program))?",
    re.IGNORECASE,
)


def start_term(title: str, description: str = "", listed: Iterable[str] = ()) -> str | None:
    """Return the term an internship starts in, such as "Summer 2027", or None.

    listed: terms the source states outright (SimplifyJobs' "terms"), trusted first. Then the
    title, then a season in the description, then a start month in the description.
    """
    for text in [*listed, title]:
        if term := _season_term(text):
            return term
    if term := _season_term(description, skip_graduation=True):
        return term
    if match := _START_MONTH.search(description):
        return f"{_TERM_OF_MONTH[_MONTHS[match.group(1).lower()]]} {match.group(2)}"
    return None


def duration_months(title: str, description: str = "") -> int | None:
    """Return an internship's length in months (4, 8, 12 or 16), from the title first."""
    for text in (title, description):
        for match in _DURATION.finditer(text):
            whole = match.group(0).lower()
            has_context = (
                match.group("after")
                or whole.startswith(("duration", "term length", "for ", "a ", "an ", "the "))
                or text is title
            )
            if has_context:
                first = match.group(1).lower()
                return _WORDS.get(first) or int(first)
    return None


def _season_term(text: str, *, skip_graduation: bool = False) -> str | None:
    """Return the first "Season YYYY" in text, as "Summer 2027"; skip graduation dates."""
    for match in _SEASON_YEAR.finditer(text):
        if skip_graduation and _GRADUATION.search(text[max(0, match.start() - 60) : match.start()]):
            continue
        year = match.group(2)
        return f"{_SEASON[match.group(1).lower()]} {year if len(year) == 4 else '20' + year}"
    return None

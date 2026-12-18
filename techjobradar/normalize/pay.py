"""Read a posting's pay range from the structured pay fields each ATS has (docs/sources.md).

One shape for all three, a Pay: the range, its currency and its period (hour, week, month or
year), in whole currency units. Pay written only in the description is not read.

- Greenhouse: pay_input_ranges[], in cents, with no period. The range's title often names one
  ("Hourly Pay Range", "Annual Salary"); otherwise the size decides: under 500 is hourly, from
  10,000 yearly, anything between is left out. A job can have one range per place: a CAD range
  is preferred. "On Target Earnings" includes commission, so it isn't pay here.
- Lever: salaryRange, with its interval ("per-hour-wage", "per-year-salary"...). "one-time" is
  left out.
- Ashby: compensation.summaryComponents[], the "Salary" component, with its interval ("1 HOUR",
  "1 YEAR"...).

Workable's public endpoint has no pay field, and SimplifyJobs lists have none, so read_pay
gives None for both.

A range that can't be pay for its period is left out rather than guessed at: real data had
"1 YEAR" for 40 to 51, surely hourly (Rivian on Ashby, 2026-12-18). The limits are wide on
purpose; they only catch a period that doesn't fit the numbers.
"""

import re
from dataclasses import dataclass
from typing import Any, Literal

from techjobradar.normalize.fields import dicts, get_path

Period = Literal["hour", "week", "month", "year"]

# What pay per period can plausibly be, in any currency TechJobRadar sees (CAD, USD, EUR, GBP).
_PLAUSIBLE: dict[str, tuple[float, float]] = {
    "hour": (5, 500),
    "week": (200, 20_000),
    "month": (500, 60_000),
    "year": (10_000, 2_000_000),
}
_LEVER_PERIODS: dict[str, Period] = {
    "per-hour-wage": "hour",
    "per-week-wage": "week",
    "per-month-salary": "month",
    "per-year-salary": "year",
}
_ASHBY_PERIODS: dict[str, Period] = {
    "1 HOUR": "hour",
    "1 WEEK": "week",
    "1 MONTH": "month",
    "1 YEAR": "year",
}
# Words in a Greenhouse range's title that name its period.
_TITLE_PERIODS: list[tuple[re.Pattern[str], Period]] = [
    (re.compile(r"\b(hourly|per hour|an hour|/hour|/hr)\b", re.IGNORECASE), "hour"),
    (re.compile(r"\b(monthly|per month|a month)\b", re.IGNORECASE), "month"),
    (re.compile(r"\b(annual|annually|yearly|per year|a year)\b", re.IGNORECASE), "year"),
]
_COMMISSION = re.compile(r"\b(on[- ]target|ote)\b", re.IGNORECASE)


@dataclass(frozen=True)
class Pay:
    """A pay range: the lowest and highest pay, in whole units of currency, per period."""

    low: float
    high: float
    currency: str  # ISO 4217: "CAD", "USD"
    period: Period


def read_pay(source: str, job: Any) -> Pay | None:
    """Return a raw job's pay range, or None if it states none that can be trusted."""
    if not isinstance(job, dict):
        return None
    if source == "greenhouse":
        pay = _greenhouse(job)
    elif source == "lever":
        pay = _lever(job)
    elif source == "ashby":
        pay = _ashby(job)
    else:
        return None
    return pay if pay is not None and _plausible(pay) else None


def _greenhouse(job: dict[str, Any]) -> Pay | None:
    """The first CAD range, else the first range; never On Target Earnings."""
    ranges = [
        r for r in dicts(job.get("pay_input_ranges")) if not _COMMISSION.search(_text(r, "title"))
    ]
    ranges.sort(key=lambda r: r.get("currency_type") != "CAD")  # CAD first, order kept otherwise
    for found in ranges:
        low, high = _number(found.get("min_cents")), _number(found.get("max_cents"))
        currency = found.get("currency_type")
        if low is None or high is None or not isinstance(currency, str):
            continue
        low, high = low / 100, high / 100
        period = _period_in_title(_text(found, "title")) or _period_by_size(high)
        return Pay(low, high, currency, period) if period else None
    return None


def _lever(job: dict[str, Any]) -> Pay | None:
    found = job.get("salaryRange")
    if not isinstance(found, dict):
        return None
    return _pay(
        found.get("min"),
        found.get("max"),
        found.get("currency"),
        _LEVER_PERIODS.get(str(found.get("interval"))),
    )


def _ashby(job: dict[str, Any]) -> Pay | None:
    components = dicts(get_path(job, "compensation", "summaryComponents"))
    for found in components:
        if found.get("compensationType") == "Salary":
            return _pay(
                found.get("minValue"),
                found.get("maxValue"),
                found.get("currencyCode"),
                _ASHBY_PERIODS.get(str(found.get("interval"))),
            )
    return None


def _pay(low: Any, high: Any, currency: Any, period: Period | None) -> Pay | None:
    """Build a Pay when every part is there; a missing low or high takes the other's value."""
    low, high = _number(low), _number(high)
    low, high = (low if low is not None else high), (high if high is not None else low)
    if low is None or high is None or not isinstance(currency, str) or period is None:
        return None
    return Pay(low, high, currency, period)


def _plausible(pay: Pay) -> bool:
    """True if the range fits its period and goes the right way up."""
    floor, ceiling = _PLAUSIBLE[pay.period]
    return 0 < pay.low <= pay.high and floor <= pay.high <= ceiling


def _period_in_title(title: str) -> Period | None:
    for pattern, period in _TITLE_PERIODS:
        if pattern.search(title):
            return period
    return None


def _period_by_size(high: float) -> Period | None:
    """Greenhouse states no period: under 500 is hourly, from 10,000 yearly, else unknown."""
    if high < 500:
        return "hour"
    if high >= 10_000:
        return "year"
    return None


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _text(item: dict[str, Any], key: str) -> str:
    value = item.get(key)
    return value if isinstance(value, str) else ""

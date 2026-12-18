"""Prove pay ranges are read from each ATS as normalize/pay.py documents. The shapes are cut
down from real responses (docs/sources.md); the odd cases are real ones from 2026-12-18."""

import pytest

from techjobradar.normalize.pay import Pay, read_pay


def greenhouse(*ranges: tuple[int, int, str, str]) -> dict:
    """A Greenhouse job with pay_input_ranges of (min_cents, max_cents, currency, title)."""
    return {
        "pay_input_ranges": [
            {"min_cents": low, "max_cents": high, "currency_type": currency, "title": title}
            for low, high, currency, title in ranges
        ]
    }


@pytest.mark.parametrize(
    ("job", "expected"),
    [
        # Cents become dollars; the title names the period.
        (greenhouse((2600, 3500, "USD", "Hourly Pay Range")), Pay(26.0, 35.0, "USD", "hour")),
        (
            greenhouse((9_450_000, 11_800_000, "CAD", "The base pay ranges from...")),
            Pay(94_500.0, 118_000.0, "CAD", "year"),
        ),  # no period named: yearly by its size
        (greenhouse((2400, 2400, "CAD", "Pay Range")), Pay(24.0, 24.0, "CAD", "hour")),
        # One range per place: a CAD range wins wherever it is in the list.
        (
            greenhouse(
                (12_000_000, 15_000_000, "USD", "New York"),
                (9_000_000, 11_000_000, "CAD", "Toronto"),
            ),
            Pay(90_000.0, 110_000.0, "CAD", "year"),
        ),
        # Commission isn't pay here; the next range is used.
        (
            greenhouse(
                (20_000_000, 25_000_000, "USD", "On Target Earnings"),
                (12_000_000, 14_000_000, "USD", "Base"),
            ),
            Pay(120_000.0, 140_000.0, "USD", "year"),
        ),
        (greenhouse((300_000, 400_000, "USD", "Pay Range")), None),  # $3,000-4,000: per what?
        ({"pay_input_ranges": []}, None),  # Greenhouse's "no pay"
    ],
)
def test_greenhouse(job: dict, expected: Pay | None) -> None:
    assert read_pay("greenhouse", job) == expected


@pytest.mark.parametrize(
    ("salary_range", "expected"),
    [
        (
            {"min": 22, "max": 28, "currency": "CAD", "interval": "per-hour-wage"},
            Pay(22.0, 28.0, "CAD", "hour"),
        ),
        (
            {"min": 2000, "max": 2000, "currency": "EUR", "interval": "per-month-salary"},
            Pay(2000.0, 2000.0, "EUR", "month"),
        ),
        ({"min": 5000, "max": 5000, "currency": "USD", "interval": "one-time"}, None),  # a bonus
        (None, None),  # Lever's "no pay": the key is missing
    ],
)
def test_lever(salary_range: dict | None, expected: Pay | None) -> None:
    job = {} if salary_range is None else {"salaryRange": salary_range}
    assert read_pay("lever", job) == expected


def ashby(*components: dict) -> dict:
    return {"compensation": {"summaryComponents": list(components)}}


@pytest.mark.parametrize(
    ("job", "expected"),
    [
        (
            ashby(
                {
                    "compensationType": "Salary",
                    "interval": "1 MONTH",
                    "currencyCode": "USD",
                    "minValue": 6000,
                    "maxValue": 10000,
                }
            ),
            Pay(6000.0, 10000.0, "USD", "month"),
        ),
        # Equity comes first here; the Salary component is the pay.
        (
            ashby(
                {
                    "compensationType": "EquityCashValue",
                    "interval": "1 YEAR",
                    "currencyCode": "USD",
                    "minValue": 10000,
                    "maxValue": 20000,
                },
                {
                    "compensationType": "Salary",
                    "interval": "1 HOUR",
                    "currencyCode": "CAD",
                    "minValue": 25,
                    "maxValue": 30,
                },
            ),
            Pay(25.0, 30.0, "CAD", "hour"),
        ),
        # Rivian: "1 YEAR" for 40 to 51, surely hourly. Left out, not guessed.
        (
            ashby(
                {
                    "compensationType": "Salary",
                    "interval": "1 YEAR",
                    "currencyCode": "USD",
                    "minValue": 40,
                    "maxValue": 51,
                }
            ),
            None,
        ),
        ({"compensation": None}, None),
    ],
)
def test_ashby(job: dict, expected: Pay | None) -> None:
    assert read_pay("ashby", job) == expected


def test_simplify_lists_have_no_pay() -> None:
    assert read_pay("simplify", {"title": "Intern"}) is None

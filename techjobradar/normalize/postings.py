"""Turn one raw job from any supported ATS into the same small set of fields: a Posting.

Each ATS names its fields differently (docs/sources.md): the title is "title" on Greenhouse
and Ashby but "text" on Lever, the link is "absolute_url", "hostedUrl" or "jobUrl", even the id
is "shortcode" on Workable, and so on. This module is the one place that knows those names, so
the loader can treat every source the same way. Values are only tidied (whitespace, one
spelling for workplace types), never guessed.

The exception is where a job is: in_canada, in_ontario, in_gta and remote are judged by location.py
from every location field of the raw job, including fields the location text leaves out,
such as Greenhouse's offices. They have to be judged here, because the raw job isn't stored.
"""

import html
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from techjobradar.normalize.fields import clean_text, dicts, get_path, strings
from techjobradar.normalize.internship import duration_months, is_internship, start_term
from techjobradar.normalize.location import (
    is_in_canada,
    is_in_gta,
    is_in_ontario,
    is_remote,
    job_place,
    workable_place_text,
    workable_places,
)
from techjobradar.normalize.pay import Pay, read_pay
from techjobradar.normalize.skills import find_skills


@dataclass(frozen=True)
class Posting:
    """One posting's fields, the same for every ATS: what a row of core.jobs holds."""

    source_job_id: str
    title: str
    location: str | None  # every location the posting names, joined with "; "
    department: str | None
    employment_type: str | None  # as the ATS writes it, such as "FullTime" or "Intern"
    workplace_type: str | None  # "remote", "hybrid" or "onsite" when the ATS says
    url: str | None
    posted_at: datetime | None  # the ATS's own date, always with a time zone
    in_canada: bool  # in Canada, or remote and open to people in Canada
    in_ontario: bool  # names a place in Ontario
    remote: bool  # remote, by the ATS's workplace type, else by the location text
    in_gta: bool = False  # names a place in the Greater Toronto Area (so also Ontario, Canada)
    start_term: str | None = None  # an internship's start, such as "Summer 2027"
    duration_months: int | None = None  # an internship's length: 4, 8, 12 or 16
    pay: Pay | None = None  # the structured pay range, if the ATS gives one (normalize/pay.py)
    # The skills an internship's description names (normalize/skills.py): [] when it names
    # none, None when there is no description to read (SimplifyJobs, or not an internship).
    skills: list[str] | None = None
    # The employer, only when one board holds many (simplify); else None, and the board's
    # company in core.companies is the employer.
    company_name: str | None = None


class InvalidPosting(ValueError):
    """A raw job that can't become a Posting. The message says why, for the log."""


def read_posting(source: str, job: Any) -> Posting:
    """Return a raw job's fields as a Posting, or raise InvalidPosting saying what's missing.

    A posting needs an id (to recognise it in the next run) and a title (to show it).
    Every other field may be missing; it is then None.
    """
    if not isinstance(job, dict):
        raise InvalidPosting(f"not a JSON object but {type(job).__name__}")
    fields = _READERS[source](job)
    source_job_id = _job_id(fields["id"])
    if source_job_id is None:
        raise InvalidPosting("no id")
    title = clean_text(fields["title"])
    if title is None:
        raise InvalidPosting("no title")
    place = job_place(source, job)
    internship = is_internship(title)
    # The description is read only for internships, and never stored (CLAUDE.md rule 6).
    description = description_text(source, job) if internship else ""
    return Posting(
        source_job_id=source_job_id,
        title=title,
        location=clean_text(fields["location"]),
        department=clean_text(fields["department"]),
        employment_type=clean_text(fields["employment_type"]),
        workplace_type=_workplace(fields["workplace_type"]),
        url=clean_text(fields["url"]),
        posted_at=fields["posted_at"],
        in_canada=is_in_canada(place),
        in_ontario=is_in_ontario(place),
        remote=is_remote(place),
        in_gta=is_in_gta(place),
        company_name=clean_text(fields.get("company_name")),
        start_term=(
            start_term(title, description, strings(fields.get("terms") or []))
            if internship
            else None
        ),
        duration_months=duration_months(title, description) if internship else None,
        pay=read_pay(source, job),
        skills=find_skills(description) if description else None,
    )


_TAG = re.compile(r"<[^>]+>")


def description_text(source: str, job: dict[str, Any]) -> str:
    """Return a job's description as plain text with single spaces; "" if it has none.

    Each ATS has its own (docs/sources.md): Greenhouse's `content` is HTML that is escaped once
    more (`&lt;p&gt;`), so it is unescaped, stripped of tags, then unescaped again for the
    entities inside; Lever splits it into descriptionPlain, lists and additionalPlain; Ashby
    has descriptionPlain; Workable's description is plain HTML. SimplifyJobs lists have none.
    """
    if source == "greenhouse":
        content = job.get("content")
        text = (
            html.unescape(_TAG.sub(" ", html.unescape(content))) if isinstance(content, str) else ""
        )
    elif source == "lever":
        parts = [job.get("descriptionPlain"), job.get("additionalPlain")]
        for item in dicts(job.get("lists")):
            content = item.get("content")
            parts += [
                item.get("text"),
                _TAG.sub(" ", content) if isinstance(content, str) else None,
            ]
        text = " ".join(part for part in parts if isinstance(part, str))
    elif source == "ashby":
        plain = job.get("descriptionPlain")
        text = plain if isinstance(plain, str) else ""
    elif source == "workable":
        description = job.get("description")  # HTML, escaped once, as HTML always is
        text = _plain(description) if isinstance(description, str) else ""
    else:
        text = ""
    return " ".join(text.split())


def _plain(fragment: str) -> str:
    """Turn HTML (Workable's description) into text: drop the tags, decode the entities."""
    return html.unescape(_TAG.sub(" ", fragment))


def _greenhouse(job: dict[str, Any]) -> dict[str, Any]:
    """Greenhouse has no employment or workplace type, and dates in ISO 8601 with an offset."""
    departments = [department.get("name") for department in dicts(job.get("departments"))]
    return {
        "id": job.get("id"),  # an integer
        "title": job.get("title"),
        "location": get_path(job, "location", "name"),
        "department": _join(departments),
        "employment_type": None,
        "workplace_type": None,
        "url": job.get("absolute_url"),
        "posted_at": _iso_time(job.get("first_published")),
    }


def _lever(job: dict[str, Any]) -> dict[str, Any]:
    """Lever puts most fields under "categories" and dates in Unix milliseconds."""
    locations = get_path(job, "categories", "allLocations")
    location = _join(locations if isinstance(locations, list) else [])
    return {
        "id": job.get("id"),  # a UUID
        "title": job.get("text"),
        "location": location or get_path(job, "categories", "location"),
        # department is often missing (11 of 190 Step 2 postings); team is always there.
        "department": get_path(job, "categories", "department")
        or get_path(job, "categories", "team"),
        "employment_type": get_path(job, "categories", "commitment"),
        "workplace_type": job.get("workplaceType"),
        "url": job.get("hostedUrl"),
        "posted_at": _unix_time(job.get("createdAt"), per_second=1000),
    }


def _ashby(job: dict[str, Any]) -> dict[str, Any]:
    """Ashby lists extra places in secondaryLocations; publishedAt is when it was last published."""
    places = [job, *dicts(job.get("secondaryLocations"))]
    return {
        "id": job.get("id"),  # a UUID, although the docs leave it out
        "title": job.get("title"),
        "location": _join([place.get("location") for place in places]),
        "department": job.get("department"),
        "employment_type": job.get("employmentType"),
        "workplace_type": job.get("workplaceType"),
        "url": job.get("jobUrl"),
        "posted_at": _iso_time(job.get("publishedAt")),
    }


def _simplify(job: dict[str, Any]) -> dict[str, Any]:
    """A SimplifyJobs posting: one list holds many employers, and dates are Unix seconds.

    category is SimplifyJobs' own job category ("Software", "AI/ML/Data", "Hardware"); it is
    the nearest thing to a department. The lists don't say full-time or intern, and the
    location text says remote, so employment and workplace types stay None.
    """
    locations = job.get("locations")
    return {
        "id": job.get("id"),
        "title": job.get("title"),
        "location": _join(locations if isinstance(locations, list) else []),
        "department": job.get("category"),
        "employment_type": None,
        "workplace_type": None,
        "url": job.get("url"),
        "posted_at": _unix_time(job.get("date_posted"), per_second=1),
        "company_name": job.get("company_name"),
        "terms": job.get("terms"),  # ["Summer 2027"], or ["N/A"] when SimplifyJobs doesn't know
    }


def _workable(job: dict[str, Any]) -> dict[str, Any]:
    """Workable calls its id "shortcode", writes each place as city, region and country, and
    gives dates without a time of day.

    telecommuting says only whether a job is remote. When it isn't, the job may be on-site or
    hybrid, so the workplace type stays unknown rather than guessed.
    """
    return {
        "id": job.get("shortcode"),
        "title": job.get("title"),
        "location": _join([workable_place_text(place) for place in workable_places(job)]),
        "department": job.get("department"),
        "employment_type": job.get("employment_type"),
        "workplace_type": "remote" if job.get("telecommuting") is True else None,
        "url": job.get("url"),  # https://apply.workable.com/j/<shortcode>
        "posted_at": _day(job.get("published_on")),
    }


# Each reader returns the same keys: id, title, location, department, employment_type,
# workplace_type, url and posted_at; simplify adds company_name and terms.
_READERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "greenhouse": _greenhouse,
    "lever": _lever,
    "ashby": _ashby,
    "workable": _workable,
    "simplify": _simplify,
}


def _job_id(value: Any) -> str | None:
    """Return the job's id as text: Greenhouse ids are integers, Lever and Ashby use UUIDs,
    Workable 10-character shortcodes such as "54A244302B"."""
    if isinstance(value, int) and not isinstance(value, bool):  # True is an int in Python
        return str(value)
    return clean_text(value)


def _join(values: list[Any]) -> str | None:
    """Join the distinct non-empty texts with "; ", in order; None if there are none."""
    distinct = dict.fromkeys(strings(values))  # a dict keeps the first of each, in order
    return "; ".join(distinct) or None


def _workplace(value: Any) -> str | None:
    """Spell workplace types one way: Ashby's "OnSite" and Lever's "on-site" become "onsite"."""
    text = clean_text(value)
    return text.casefold().replace("-", "") if text else None


def _iso_time(value: Any) -> datetime | None:
    """Read an ISO 8601 time; None if it's missing, unreadable, or has no time zone."""
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else None  # never guess a time zone


def _day(value: Any) -> datetime | None:
    """Read a date without a time of day, such as Workable's "2024-11-20", as midnight UTC.

    Only the day is known, and the day is all that is ever shown (alerts print the UTC date),
    so midnight UTC keeps it. None if the value isn't a date.
    """
    if not isinstance(value, str):
        return None
    try:
        day = date.fromisoformat(value)
    except ValueError:
        return None
    return datetime(day.year, day.month, day.day, tzinfo=UTC)


def _unix_time(value: Any, *, per_second: int) -> datetime | None:
    """Read a Unix time; None if it isn't one.

    per_second is how many units make a second: 1000 for Lever's milliseconds, 1 for
    SimplifyJobs' seconds. Reading one as the other would put a date in 1970 or year 50000.
    """
    if not isinstance(value, int | float) or isinstance(value, bool):
        return None
    try:
        return datetime.fromtimestamp(value / per_second, UTC)
    except (OverflowError, OSError, ValueError):
        return None

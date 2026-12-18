"""Prove the API returns what the mart views hold, and can't write to the database.

FastAPI's TestClient calls the app in-process, without a server or network. The db fixture
points DATABASE_URL at the throwaway test database, so the API reads the rows each test adds.
"""

from collections.abc import Iterator
from datetime import timedelta

import psycopg
import pytest
from fastapi.testclient import TestClient

from techjobradar.api.app import app
from techjobradar.api.checks import read_checks, run_checks
from techjobradar.db.connection import connect
from tests.test_mart import (
    T0,
    add_board,
    add_intern,
    add_job,
    add_postings,
    days_ago,
    set_fetch,
)


@pytest.fixture
def api(db: psycopg.Connection, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """A client for the app, reading the test database, as the local (not public) site."""
    monkeypatch.delenv("TJR_PUBLIC", raising=False)
    with TestClient(app) as client:
        yield client


def test_the_api_connection_refuses_writes(db: psycopg.Connection) -> None:
    with connect(autocommit=True, read_only=True) as conn:
        with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
            conn.execute(
                "INSERT INTO core.companies (source, board_token, name) VALUES ('a', 'b', 'c')"
            )


def test_health_lists_problem_boards_first(api: TestClient, db: psycopg.Connection) -> None:
    ok, broken, gone = add_board(db, "Alpha"), add_board(db, "Zeta"), add_board(db, "Mu")
    set_fetch(db, ok, "success", hours=5)
    set_fetch(db, broken, "failed", hours=5)
    set_fetch(db, gone, "not_found", hours=5)
    add_job(db, ok, 1)

    body = api.get("/api/health").json()

    assert [(b["name"], b["health"]) for b in body["boards"]] == [
        ("Zeta", "failed"),
        ("Mu", "not_found"),
        ("Alpha", "ok"),
    ]
    assert body["boards"][2]["open_postings"] == 1
    assert body["latest_fetch"] == (T0 + timedelta(hours=5)).isoformat().replace("+00:00", "Z")


def test_health_counts_every_label_zeros_included(api: TestClient, db: psycopg.Connection) -> None:
    set_fetch(db, add_board(db), "success")

    counts = api.get("/api/health").json()["counts"]

    assert counts == {
        "failed": 0,
        "not_found": 0,
        "suspicious_empty": 0,
        "stale": 0,
        "unknown": 0,
        "empty": 0,
        "ok": 1,
    }


def test_health_on_an_empty_database(api: TestClient) -> None:
    body = api.get("/api/health").json()

    assert body["boards"] == []
    assert body["latest_fetch"] is None


def test_the_api_documents_itself(api: TestClient) -> None:
    paths = api.get("/openapi.json").json()["paths"]

    assert "/api/health" in paths


# /api/jobs


def add_jobs_market(db: psycopg.Connection) -> dict[str, int]:
    """Add one posting of each kind the filters pick out; return {kind: job_id}."""
    acme = add_board(db)
    add_job(db, acme, 0, title="Office Manager", first_seen_at=days_ago(30))  # first load
    ids = {
        "toronto_intern": add_job(
            db,
            acme,
            1,
            title="Data Engineering Intern",
            in_canada=True,
            in_ontario=True,
            first_seen_at=days_ago(1),
        ),
        "vancouver_new_grad": add_job(
            db,
            acme,
            2,
            title="Software Engineer, New Grad",
            in_canada=True,
            first_seen_at=days_ago(10),
        ),
        "remote_canada": add_job(
            db,
            acme,
            3,
            title="Backend Engineer",
            in_canada=True,
            remote=True,
            workplace_type="remote",
            first_seen_at=days_ago(20),
        ),
        "us_remote": add_job(
            db,
            acme,
            4,
            title="Data Analyst",
            remote=True,
            first_seen_at=days_ago(25),
        ),
    }
    db.execute(
        "INSERT INTO ops.alerts_sent (job_id, channel, sent_at) VALUES (%s, 'telegram', %s)",
        (ids["toronto_intern"], T0),
    )
    return ids


def found(api: TestClient, query: str = "") -> list[int]:
    """Return the job_ids /api/jobs?<query> lists, in its order."""
    response = api.get(f"/api/jobs?{query}")
    assert response.status_code == 200, response.text
    return [job["job_id"] for job in response.json()["jobs"]]


def test_no_filter_lists_every_open_posting_newest_first(
    api: TestClient, db: psycopg.Connection
) -> None:
    ids = add_jobs_market(db)
    add_job(db, add_board(db, "Gone"), 1, status="closed")

    assert found(api) == [
        ids["toronto_intern"],
        ids["vancouver_new_grad"],
        ids["remote_canada"],
        ids["us_remote"],
        1,  # Acme's first-load posting, seen 30 days ago
    ]


@pytest.mark.parametrize(
    ("query", "kinds"),
    [
        ("canada=true", ["toronto_intern", "vancouver_new_grad", "remote_canada"]),
        ("ontario=true", ["toronto_intern"]),
        ("remote=true", ["remote_canada", "us_remote"]),
        ("canada=true&remote=true", ["remote_canada"]),  # filters combine with AND
        ("new=true", ["toronto_intern"]),
        ("for_me=true", ["toronto_intern"]),
        ("level=intern_coop", ["toronto_intern"]),
        ("level=new_grad", ["vancouver_new_grad"]),
        ("q=engineer", ["toronto_intern", "vancouver_new_grad", "remote_canada"]),  # any case
        ("q=ACME", ["toronto_intern", "vancouver_new_grad", "remote_canada", "us_remote"]),
    ],
)
def test_each_filter_keeps_only_its_postings(
    api: TestClient, db: psycopg.Connection, query: str, kinds: list[str]
) -> None:
    ids = add_jobs_market(db)
    expected = [ids[kind] for kind in kinds]
    if query == "q=ACME":
        expected.append(1)  # the employer matches every Acme posting

    assert found(api, query) == expected


def test_an_unknown_level_is_refused_before_any_sql(api: TestClient) -> None:
    response = api.get("/api/jobs?level=senior")

    assert response.status_code == 422


@pytest.mark.parametrize("keyword", ["'; DROP TABLE core.jobs; --", "%", "_", "\\"])
def test_a_keyword_is_only_ever_text(api: TestClient, db: psycopg.Connection, keyword: str) -> None:
    add_jobs_market(db)

    assert api.get("/api/jobs", params={"q": keyword}).json()["total"] == 0
    assert db.execute("SELECT count(*) FROM core.jobs").fetchone() == (5,)  # table still there


def test_postings_come_in_pages_of_fifty(api: TestClient, db: psycopg.Connection) -> None:
    acme = add_board(db)
    for number in range(1, 121):
        add_job(db, acme, number)

    first, last, beyond = (api.get(f"/api/jobs?page={n}").json() for n in (1, 3, 4))

    assert (first["total"], first["pages"], len(first["jobs"])) == (120, 3, 50)
    assert len(last["jobs"]) == 20
    assert beyond["jobs"] == [] and beyond["total"] == 120
    every_id = [
        job["job_id"] for n in (1, 2, 3) for job in api.get(f"/api/jobs?page={n}").json()["jobs"]
    ]
    assert sorted(every_id) == list(range(1, 121))  # each posting on exactly one page
    assert api.get("/api/jobs?page=0").status_code == 422


def test_a_posting_shows_only_what_the_page_needs(api: TestClient, db: psycopg.Connection) -> None:
    add_job(db, add_board(db), 1, department="Data", location="Toronto, ON")

    [job] = api.get("/api/jobs").json()["jobs"]

    assert set(job) == {
        "job_id",
        "title",
        "company",
        "location",
        "workplace",
        "url",
        "first_seen_at",
        "is_new",
        "start_term",
        "duration_months",
    }


# /api/market, checked against the hand-written queries in sql/check_counts.sql


def add_bigger_market(db: psycopg.Connection) -> None:
    """The Jobs market plus enough postings (over 10) for shares, on two kinds of board."""
    add_jobs_market(db)
    beta = add_board(db, "Beta")
    for number, workplace in enumerate(["hybrid", "onsite", "unspecified", None, "remote"] * 2):
        add_job(db, beta, number, workplace_type=workplace, in_canada=number % 2 == 0)
    simplify = add_board(db, "SimplifyJobs internships", source="simplify")
    add_job(db, simplify, 1, company_name="Beta", in_canada=True, in_ontario=True)
    add_job(db, simplify, 2, company_name="TD Bank", in_canada=None, in_ontario=None, remote=None)


def test_the_check_file_has_every_check() -> None:
    assert set(read_checks()) == {
        "summary", "top_companies", "regions", "workplaces",
        "intern_summary", "intern_employers_gta", "intern_pay_ontario", "intern_skills_gta",
    }  # fmt: skip


def test_the_market_matches_the_hand_written_queries(
    api: TestClient, db: psycopg.Connection
) -> None:
    add_bigger_market(db)
    checks = {name: [tuple(row) for row in rows] for name, rows in run_checks(db).items()}

    body = api.get("/api/market").json()

    summary = ("open_postings", "new_this_week", "for_me", "for_me_new_this_week")
    assert [tuple(body[key] for key in summary)] == checks["summary"]
    assert [
        (c["company"], c["open_postings"], c["open_in_canada"]) for c in body["top_companies"]
    ] == checks["top_companies"]
    for key, rows in (("regions", body["regions"]), ("workplaces", body["workplaces"])):
        label = key.removesuffix("s")
        assert [(row[label], row["open_postings"]) for row in rows] == checks[key]
        total = sum(row["open_postings"] for row in rows)
        assert total == body["open_postings"]  # none dropped or counted twice
        for row in rows:  # share = count / total: total ÷ total (docs/metrics.md)
            assert row["share"] == pytest.approx(row["open_postings"] / total)


def test_employers_can_be_ranked_by_postings_in_canada(
    api: TestClient, db: psycopg.Connection
) -> None:
    acme, beta = add_board(db, "Acme"), add_board(db, "Beta")
    add_postings(db, acme, 5, 1)  # 5 open, none in Canada
    add_postings(db, beta, 2, 1, in_canada=True)

    def ranking(by: str) -> list[str]:
        companies = api.get(f"/api/market?rank_companies_by={by}").json()["top_companies"]
        return [company["company"] for company in companies]

    assert ranking("open") == ["Acme", "Beta"]
    assert ranking("in_canada") == ["Beta", "Acme"]
    assert api.get("/api/market?rank_companies_by=salary").status_code == 422


def test_the_market_on_an_empty_database(api: TestClient) -> None:
    body = api.get("/api/market").json()

    assert (body["open_postings"], body["top_companies"], body["data_as_of"]) == (0, [], None)
    assert {row["share"] for row in body["regions"] + body["workplaces"]} == {None}
    assert len(body["regions"]) == 5 and len(body["workplaces"]) == 4  # zeros still listed


# The public site (TJR_PUBLIC=1): no SimplifyJobs postings listed, nothing about "for me".


def add_public_market(db: psycopg.Connection) -> None:
    """One Greenhouse posting that was alerted, and one SimplifyJobs posting."""
    acme = add_board(db)
    alerted = add_job(db, acme, 1, in_canada=True)
    db.execute(
        "INSERT INTO ops.alerts_sent (job_id, channel, sent_at) VALUES (%s, 'telegram', %s)",
        (alerted, T0),
    )
    simplify = add_board(db, "SimplifyJobs internships", source="simplify")
    add_job(db, simplify, 1, company_name="TD Bank", in_canada=True)


def test_the_local_site_shows_everything(api: TestClient, db: psycopg.Connection) -> None:
    add_public_market(db)

    assert api.get("/api/config").json() == {"public": False}
    assert api.get("/api/jobs").json()["total"] == 2
    assert api.get("/api/market").json()["for_me"] == 1


def test_the_public_site_lists_no_simplify_posting(
    api: TestClient, db: psycopg.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_public_market(db)
    monkeypatch.setenv("TJR_PUBLIC", "1")

    assert api.get("/api/config").json() == {"public": True}
    assert [job["company"] for job in api.get("/api/jobs").json()["jobs"]] == ["Acme"]
    assert api.get("/api/jobs?q=TD").json()["total"] == 0  # not even by searching for it
    # Totals aren't a copy of the list, so the Market numbers still count it.
    assert api.get("/api/market").json()["open_postings"] == 2


def test_the_public_site_says_nothing_about_my_alerts(
    api: TestClient, db: psycopg.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_public_market(db)
    monkeypatch.setenv("TJR_PUBLIC", "true")

    market = api.get("/api/market").json()
    assert (market["for_me"], market["for_me_new_this_week"]) == (None, None)
    assert api.get("/api/jobs?for_me=true").status_code == 403


# /api/interns, checked against the hand-written intern queries


def add_intern_market(db: psycopg.Connection) -> None:
    """GTA internships with pay and skills, others in Ottawa and Vancouver, and some noise."""
    acme, beta = add_board(db, "Acme"), add_board(db, "Beta")
    for number in range(1, 11):  # 10 paid GTA internships: $20 to $29 an hour
        add_intern(db, acme, number, "toronto", pay_low=19 + number, pay_high=19 + number,
                   pay_currency="CAD", pay_period="hour",
                   skills=["Python", "SQL"] if number <= 6 else [])  # fmt: skip
    add_intern(db, beta, 1, "ottawa", title="Hardware Engineering Intern", skills=["C++"])
    add_intern(db, beta, 2, "vancouver", start_term="Summer 2027")
    add_intern(db, beta, 3, "toronto", title="Software Engineer")  # not an internship
    simplify = add_board(db, "SimplifyJobs internships", source="simplify")
    add_intern(db, simplify, 1, "toronto", company_name="TD", start_term="Summer 2027")


def test_the_intern_market_matches_the_hand_written_queries(
    api: TestClient, db: psycopg.Connection
) -> None:
    add_intern_market(db)
    checks = {name: [tuple(row) for row in rows] for name, rows in run_checks(db).items()}

    areas = {
        key: api.get(f"/api/interns?area={key}").json() for key in ("gta", "ontario", "canada")
    }

    assert [(body["area"], body["open_postings"]) for body in areas.values()] == checks[
        "intern_summary"
    ]
    gta, ontario = areas["gta"], areas["ontario"]
    assert [(e["company"], e["open_postings"]) for e in gta["employers"]] == checks[
        "intern_employers_gta"
    ]
    assert [(s["skill"], s["postings"]) for s in gta["skills"]] == checks["intern_skills_gta"]
    [(paid, median)] = checks["intern_pay_ontario"]
    assert (ontario["pay"]["postings"], ontario["pay"]["median_hourly_cad"]) == (
        paid,
        float(median),
    )


def test_the_intern_market_of_the_gta(api: TestClient, db: psycopg.Connection) -> None:
    add_intern_market(db)

    gta = api.get("/api/interns").json()  # the GTA by default

    assert (gta["area"], gta["open_postings"], gta["with_description"]) == ("GTA", 11, 10)
    assert gta["pay"] == {"postings": 10, "median_hourly_cad": 24.5,
                          "p25_hourly_cad": 22.25, "p75_hourly_cad": 26.75}  # fmt: skip
    assert gta["skills"][0] == {
        "skill": "Python",
        "category": "Languages",
        "postings": 6,
        "described_postings": 10,
        "share": 0.6,
    }
    languages = next(c for c in gta["skill_categories"] if c["category"] == "Languages")
    assert (languages["postings"], len(gta["skill_categories"])) == (6, 12)
    assert len(gta["roles"]) == 15 and len(gta["durations"]) == 5
    assert [t["term"] for t in gta["terms"]] == ["Summer 2027", "Not stated"]


def test_an_unknown_area_is_refused(api: TestClient) -> None:
    assert api.get("/api/interns?area=waterloo").status_code == 422


def test_jobs_can_be_filtered_to_the_gta(api: TestClient, db: psycopg.Connection) -> None:
    acme = add_board(db)
    in_toronto = add_intern(db, acme, 1, "toronto")
    add_intern(db, acme, 2, "ottawa")

    assert found(api, "gta=true") == [in_toronto]


def test_the_public_site_shows_the_intern_totals(
    api: TestClient, db: psycopg.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_intern_market(db)
    monkeypatch.setenv("TJR_PUBLIC", "1")

    gta = api.get("/api/interns").json()

    # Totals aren't a copy of the SimplifyJobs list, so its posting (TD) counts here.
    assert gta["open_postings"] == 11
    assert "TD" in [e["company"] for e in gta["employers"]]

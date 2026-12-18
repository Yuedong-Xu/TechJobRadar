"""Prove skills are found as whole words and the look-alike words are not. The phrases come
from real intern descriptions in Canada (2026-12-18)."""

import pytest

from techjobradar.normalize.skills import CATEGORIES, SKILLS, find_skills


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "languages, such as Python, Java, JavaScript/TypeScript, Go, or C++.",
            ["Python", "Java", "JavaScript", "TypeScript", "C++"],
        ),  # Go is left out on purpose
        ("Write and modify embedded C/C++ firmware", ["C++"]),
        ("experience with .NET/C# software development", ["C#", ".NET"]),
        (
            "ML libraries like scikit-learn, Tensorflow, PyTorch",
            ["TensorFlow", "PyTorch", "scikit-learn"],
        ),
        (
            "Cloud computing (Databricks/Spark, Google Cloud, Azure, AWS)",
            ["Databricks", "Spark", "AWS", "Azure", "GCP"],
        ),
        ("Microsoft Office applications (Word, Excel, PowerPoint)", ["Excel"]),
        ("experience with Mode, Hex, Tableau, or Power BI", ["Tableau", "Power BI"]),
        (
            "Node.js, Python, Azure, Postgres, Redis",
            ["Python", "PostgreSQL", "Redis", "Azure", "Node.js"],
        ),
        ("Integrate LLM-powered features", ["LLMs"]),
        ("the latest Large Language Models and Amazon Web Services", ["LLMs", "AWS"]),
        ("Basic HTML/CSS familiarity", ["HTML/CSS"]),
        ("We use Spring Boot and React.", ["React", "Spring"]),
    ],
)
def test_skills_are_found(text: str, expected: list[str]) -> None:
    assert sorted(find_skills(text)) == sorted(expected)


@pytest.mark.parametrize(
    "text",
    [
        "You will excel at working with clients and react to feedback quickly.",  # lowercase
        "Join us in Spring 2027 for a swift, hands-on term.",  # a season and an adjective
        "We spark curiosity and keep the airflow steady.",
        "Golang is nice, but the R team and a C average don't count.",
        "Our javascripting club",  # not a whole word
    ],
)
def test_look_alike_words_are_not_skills(text: str) -> None:
    assert find_skills(text) == []


def test_rust_proof_is_a_known_limit() -> None:
    # Capital-letter rules can't tell "Rust-proof" from the language. Accepted: such texts are
    # rare in intern postings, and the sample of 40 real hits had no false match.
    assert find_skills("Rust-proof coatings") == ["Rust"]


def test_every_skill_is_listed_once() -> None:
    assert len(SKILLS) == len(set(SKILLS))


def test_mobile_and_frontend_frameworks_are_found() -> None:
    found = find_skills("Build with React Native, Flutter and Next.js.")
    # React Native is built on React, so it counts as React too.
    assert sorted(found) == ["Flutter", "Next.js", "React", "React Native"]


def test_every_skill_has_one_of_the_twelve_categories() -> None:
    assert set(CATEGORIES) == set(SKILLS)
    assert len(set(CATEGORIES.values())) == 12

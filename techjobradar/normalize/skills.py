"""Find the technical skills an internship's description asks for, from a fixed dictionary.

For the intern market analysis (PLAN.md Step 9): "which skills do internships ask for?". Read
at load from the description, which isn't stored, and only for internships (internship.py).

The dictionary is small on purpose: well-known tools whose names are hard to mistake. Each
entry matches as a whole word; names that are also ordinary words match only as written with
their capital ("Excel", not "excel at"; "React", not "react to"; "Swift", "Rust"). Left out:
Go, R and C, which are too often just a word or a letter. "Spring" counts only as Spring Boot or
Spring Framework (it is also a season). The words were checked against intern descriptions in
Canada on 2026-12-18; docs/metrics.md has the precision found.
"""

import re

# (skill, pattern, case_sensitive). The pattern is a regular expression, already escaped. A
# case-sensitive entry spells every alternative with its capitals ("Google Cloud").
_SKILLS: list[tuple[str, str, bool]] = [
    # Languages
    ("Python", r"python", False),
    ("Java", r"java", False),
    ("JavaScript", r"javascript|js", False),
    ("TypeScript", r"typescript", False),
    ("C++", r"c\+\+", False),
    ("C#", r"c#", False),
    ("Rust", r"Rust", True),
    ("Kotlin", r"kotlin", False),
    ("Swift", r"Swift", True),
    ("Scala", r"scala", False),
    ("Ruby", r"Ruby", True),
    ("PHP", r"php", False),
    ("MATLAB", r"matlab", False),
    ("SQL", r"SQL", True),
    ("Bash", r"bash|shell scripting", False),
    # Data and analytics
    ("PostgreSQL", r"postgresql|postgres", False),
    ("MySQL", r"mysql", False),
    ("MongoDB", r"mongodb", False),
    ("Snowflake", r"Snowflake", True),
    ("Databricks", r"databricks", False),
    ("Spark", r"Apache Spark|PySpark|Spark", True),
    ("Kafka", r"kafka", False),
    ("Airflow", r"Airflow", True),
    ("dbt", r"dbt", False),
    ("Pandas", r"pandas", False),
    ("NumPy", r"numpy", False),
    ("Excel", r"Excel", True),
    ("Tableau", r"tableau", False),
    ("Power BI", r"power ?bi", False),
    ("Looker", r"Looker", True),
    ("ETL", r"ETL|ELT", True),
    # Machine learning
    ("PyTorch", r"pytorch", False),
    ("TensorFlow", r"tensorflow", False),
    ("scikit-learn", r"scikit-learn|sklearn", False),
    ("Machine learning", r"machine learning", False),
    ("LLMs", r"LLMs?|[Ll]arge [Ll]anguage [Mm]odels?", True),
    # Cloud and DevOps
    ("AWS", r"AWS|Amazon Web Services", True),
    ("Azure", r"azure", False),
    ("GCP", r"GCP|Google Cloud", True),
    ("Docker", r"docker", False),
    ("Kubernetes", r"kubernetes|k8s", False),
    ("Terraform", r"terraform", False),
    ("CI/CD", r"ci/cd", False),
    ("Linux", r"linux", False),
    ("Git", r"git|github|gitlab", False),
    # Web
    ("React", r"React|React\.js|ReactJS", True),
    ("Node.js", r"node\.js|nodejs", False),
    ("Angular", r"angular", False),
    ("Vue", r"vue|vue\.js", False),
    ("Django", r"django", False),
    ("Flask", r"Flask", True),
    ("FastAPI", r"fastapi", False),
    ("Spring", r"spring boot|spring framework", False),
    (".NET", r"\.net", False),
    ("HTML/CSS", r"html|css", False),
    ("REST APIs", r"rest(ful)? apis?", False),
    ("GraphQL", r"graphql", False),
    # Hardware and design
    ("Verilog", r"verilog|systemverilog", False),
    ("VHDL", r"vhdl", False),
    ("SolidWorks", r"solidworks", False),
    ("AutoCAD", r"autocad", False),
    ("Figma", r"figma", False),
]

# A skill is a whole word: no letter, digit, or the symbols that continue names such as C++,
# C# and .NET right before or after it.
_BEFORE, _AFTER = r"(?<![\w+#.])", r"(?![\w+#]|\.\w)"
_PATTERNS = [
    (skill, re.compile(_BEFORE + "(?:" + pattern + ")" + _AFTER, 0 if exact else re.IGNORECASE))
    for skill, pattern, exact in _SKILLS
]

SKILLS = tuple(skill for skill, _, _ in _SKILLS)  # every skill, in the dictionary's order


def find_skills(description: str) -> list[str]:
    """Return the dictionary's skills that the description names, in the dictionary's order."""
    return [skill for skill, pattern in _PATTERNS if pattern.search(description)]

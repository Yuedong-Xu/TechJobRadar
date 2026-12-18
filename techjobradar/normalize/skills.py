"""Find the technical skills an internship's description asks for, from a fixed dictionary.

Each skill belongs to one of 12 categories (Languages, Frontend, Backend & APIs, Mobile,
Databases, Data engineering, Data analysis & BI, Machine learning & AI, Cloud, DevOps & tools,
Hardware & CAD, Design), for "which kinds of skills do internships ask for?".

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

# (skill, category, pattern, case_sensitive). The pattern is a regular expression, already
# escaped. A case-sensitive entry spells every alternative with its capitals ("Google Cloud").
_SKILLS: list[tuple[str, str, str, bool]] = [
    # Languages
    ("Python", "Languages", r"python", False),
    ("Java", "Languages", r"java", False),
    ("JavaScript", "Languages", r"javascript|js", False),
    ("TypeScript", "Languages", r"typescript", False),
    ("C++", "Languages", r"c\+\+", False),
    ("C#", "Languages", r"c#", False),
    ("Rust", "Languages", r"Rust", True),
    ("Kotlin", "Mobile", r"kotlin", False),
    ("Swift", "Mobile", r"Swift", True),
    ("Scala", "Languages", r"scala", False),
    ("Ruby", "Languages", r"Ruby", True),
    ("PHP", "Languages", r"php", False),
    ("MATLAB", "Languages", r"matlab", False),
    ("SQL", "Databases", r"SQL", True),
    ("Bash", "Languages", r"bash|shell scripting", False),
    # Data and analytics
    ("PostgreSQL", "Databases", r"postgresql|postgres", False),
    ("MySQL", "Databases", r"mysql", False),
    ("MongoDB", "Databases", r"mongodb", False),
    ("Redis", "Databases", r"redis", False),
    ("Snowflake", "Data engineering", r"Snowflake", True),
    ("Databricks", "Data engineering", r"databricks", False),
    ("Spark", "Data engineering", r"Apache Spark|PySpark|Spark", True),
    ("Kafka", "Data engineering", r"kafka", False),
    ("Airflow", "Data engineering", r"Airflow", True),
    ("dbt", "Data engineering", r"dbt", False),
    ("Pandas", "Data analysis & BI", r"pandas", False),
    ("NumPy", "Data analysis & BI", r"numpy", False),
    ("Excel", "Data analysis & BI", r"Excel", True),
    ("Tableau", "Data analysis & BI", r"tableau", False),
    ("Power BI", "Data analysis & BI", r"power ?bi", False),
    ("Looker", "Data analysis & BI", r"Looker", True),
    ("ETL", "Data engineering", r"ETL|ELT", True),
    # Machine learning
    ("PyTorch", "Machine learning & AI", r"pytorch", False),
    ("TensorFlow", "Machine learning & AI", r"tensorflow", False),
    ("scikit-learn", "Machine learning & AI", r"scikit-learn|sklearn", False),
    ("Machine learning", "Machine learning & AI", r"machine learning", False),
    ("LLMs", "Machine learning & AI", r"LLMs?|[Ll]arge [Ll]anguage [Mm]odels?", True),
    # Cloud and DevOps
    ("AWS", "Cloud", r"AWS|Amazon Web Services", True),
    ("Azure", "Cloud", r"azure", False),
    ("GCP", "Cloud", r"GCP|Google Cloud", True),
    ("Docker", "DevOps & tools", r"docker", False),
    ("Kubernetes", "DevOps & tools", r"kubernetes|k8s", False),
    ("Terraform", "DevOps & tools", r"terraform", False),
    ("CI/CD", "DevOps & tools", r"ci/cd", False),
    ("Linux", "DevOps & tools", r"linux", False),
    ("Git", "DevOps & tools", r"git|github|gitlab", False),
    # Web
    ("React", "Frontend", r"React|React\.js|ReactJS", True),
    ("Next.js", "Frontend", r"next\.js|nextjs", False),
    ("Node.js", "Backend & APIs", r"node\.js|nodejs", False),
    ("Angular", "Frontend", r"angular", False),
    ("Vue", "Frontend", r"vue|vue\.js", False),
    ("Django", "Backend & APIs", r"django", False),
    ("Flask", "Backend & APIs", r"Flask", True),
    ("FastAPI", "Backend & APIs", r"fastapi", False),
    ("Spring", "Backend & APIs", r"spring boot|spring framework", False),
    (".NET", "Backend & APIs", r"\.net", False),
    ("HTML/CSS", "Frontend", r"html|css", False),
    ("REST APIs", "Backend & APIs", r"rest(ful)? apis?", False),
    ("GraphQL", "Backend & APIs", r"graphql", False),
    # Hardware and design
    ("Verilog", "Hardware & CAD", r"verilog|systemverilog", False),
    ("VHDL", "Hardware & CAD", r"vhdl", False),
    ("SolidWorks", "Hardware & CAD", r"solidworks", False),
    ("AutoCAD", "Hardware & CAD", r"autocad", False),
    ("Figma", "Design", r"figma", False),
    # Mobile frameworks (Swift and Kotlin above count as Mobile too: that is mostly where
    # internships ask for them)
    ("React Native", "Mobile", r"React Native", True),
    ("Flutter", "Mobile", r"flutter", False),
]

# A skill is a whole word: no letter, digit, or the symbols that continue names such as C++,
# C# and .NET right before or after it.
_BEFORE, _AFTER = r"(?<![\w+#.])", r"(?![\w+#]|\.\w)"
_PATTERNS = [
    (skill, re.compile(_BEFORE + "(?:" + pattern + ")" + _AFTER, 0 if exact else re.IGNORECASE))
    for skill, _, pattern, exact in _SKILLS
]

SKILLS = tuple(skill for skill, _, _, _ in _SKILLS)  # every skill, in the dictionary's order
# Each skill's category, for the "which kinds of skills" breakdown. mart.skill_categories (sql/
# migrations/0014) holds the same pairs, which a test keeps in step.
CATEGORIES = {skill: category for skill, category, _, _ in _SKILLS}


def find_skills(description: str) -> list[str]:
    """Return the dictionary's skills that the description names, in the dictionary's order."""
    return [skill for skill, pattern in _PATTERNS if pattern.search(description)]

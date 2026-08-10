from vantage.resume_parser import parse_resume

WRAPPED_BULLET_RESUME = """
Priya Verma
priya.verma@example.com | priyaverma.github.io

Experience
Backend Intern -- Devbutterfly Infotech
2024 -- 2025
- Refactored a legacy billing pipeline to cut processing time by nearly
  half, working closely with the platform team to validate edge cases.
- Wrote integration tests covering the new payment retry logic.

Education
MCA -- NorthCap University
2022 -- 2024
GPA: 7.4

BTech -- Delhi Technical Campus
2018 -- 2022
GPA: 7.9

Skills
AI / GenAI: LangChain, FastAPI, AWS (EC2, S3, IAM)
Frontend: React, Tailwind
"""


def test_wrapped_bullet_is_joined_not_split():
    parsed = parse_resume(WRAPPED_BULLET_RESUME)
    bullets = parsed["sections"]["Experience"][0]["bullets"]
    assert any("half" in b and "platform team" in b for b in bullets)
    # Should not have created a fake second entry from the wrapped line.
    assert len(parsed["sections"]["Experience"]) == 1


def test_second_education_entry_not_swallowed():
    parsed = parse_resume(WRAPPED_BULLET_RESUME)
    edu = parsed["sections"]["Education"]
    assert len(edu) == 2
    assert edu[0]["gpa"] == "7.4"
    assert edu[1]["gpa"] == "7.9"


def test_skills_label_prefix_stripped_and_parenthetical_preserved():
    parsed = parse_resume(WRAPPED_BULLET_RESUME)
    skills = parsed["sections"]["Skills"]
    assert "LangChain" in skills
    assert "AWS (EC2, S3, IAM)" in skills
    assert "AI / GenAI" not in skills
    assert "AI / GenAI: LangChain" not in skills


def test_header_lines_captured():
    parsed = parse_resume(WRAPPED_BULLET_RESUME)
    assert parsed["header_lines"][0] == "Priya Verma"


def test_immutable_facts_nonempty():
    parsed = parse_resume(WRAPPED_BULLET_RESUME)
    assert len(parsed["immutable_facts"]) > 0


REAL_WORLD_MESSY_RESUME = """SAMPLE CANDIDATE
Gurugram, India | sample.candidate@example.com | +91-9000000000 | Linkedin | Portfolio | GitHub
PROJECTS
PDF Q&A Chatbot - RAG-based GenAI Application - Python | LangChain | ChromaDB | OpenAI API | Streamlit
- Built an end-to-end Retrieval-Augmented Generation (RAG) pipeline enabling users to upload PDF documents and
receive accurate, context-aware answers to natural language questions.
- Implemented document chunking and embedding generation, storing vector representations in ChromaDB to enable
fast, relevant semantic search over document content.
- House Price Prediction Model
- Python | Scikit-learn | Pandas | NumPy
- Built a regression-based ML model to predict real estate prices, covering the full pipeline from data cleaning and feature
engineering to model training and evaluation.
EXPERIENCE Frontend Web Development Trainee - MACS Training Centre	Sep 2024 - Feb 2025
- Completed a 6-month structured training program building and deploying responsive web interfaces using HTML, CSS,
and JavaScript with cross-browser compatibility.
- GenerativeAI Intern 	June2025-July 2025 (6 Weeks)
- Unique Training Solutions
- Successfully completed a structured internship and certification program in Generative AI Fundamentals.
EDUCATION
Master of Computer Applications (MCA) -The NorthCap University, Gurugram - CGPA:7.5 / 10 2024 - 2026
SKILLS
Python, Scikit-learn, Pandas, NumPy, Git
"""


def test_heading_glued_to_first_entry_is_recognized():
    """Regression test: a real-world PDF-extraction artifact where the
    'EXPERIENCE' heading lands on the same line as its first entry with
    no line break. Previously the entire Experience section (and
    everything after it) got silently swallowed into whatever section
    came before it (Projects)."""
    parsed = parse_resume(REAL_WORLD_MESSY_RESUME)
    assert "Experience" in parsed["sections"]
    assert len(parsed["sections"]["Experience"]) == 2


def test_second_project_subentry_not_merged_into_first():
    """Regression test: 'House Price Prediction Model' followed by its
    own tech-stack line ('Python | Scikit-learn | ...') was previously
    read as two more bullets of the PDF Q&A Chatbot project instead of
    being recognized as a second, separate project."""
    parsed = parse_resume(REAL_WORLD_MESSY_RESUME)
    projects = parsed["sections"]["Projects"]
    assert len(projects) == 2
    assert "House Price" in projects[1]["title"]
    assert len(projects[0]["bullets"]) == 2  # only the PDF Q&A Chatbot's own bullets


def test_tab_glued_title_and_date_split_apart():
    """Regression test: 'Frontend Web Development Trainee - MACS
    Training Centre\\tSep 2024 - Feb 2025' — title/org glued to its date
    range by a bare tab character with no space — is split into a proper
    title, org, and dates rather than becoming one garbled blob."""
    parsed = parse_resume(REAL_WORLD_MESSY_RESUME)
    first_job = parsed["sections"]["Experience"][0]
    assert first_job["title"] == "Frontend Web Development Trainee"
    assert first_job["org"] == "MACS Training Centre"
    assert "2025" in first_job["dates"]

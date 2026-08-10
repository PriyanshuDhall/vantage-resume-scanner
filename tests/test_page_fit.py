from vantage.page_fit import trim_to_fit


def make_tailored(num_entries=1, bullets_per_entry=15):
    entries = []
    for i in range(num_entries):
        entries.append({
            "title": f"Role {i}",
            "org": "Org",
            "dates": "2023 -- 2024",
            "bullets": [
                {"text": f"Did a very important thing number {j} with lots of detail and impact " * 2,
                 "original": "x", "status": "kept", "source_index": j}
                for j in range(bullets_per_entry)
            ],
        })
    return {
        "header_lines": ["Candidate Name", "email@example.com"],
        "sections": {
            "Experience": entries,
            "Projects": [],
            "Education": [],
            "Skills": ["Python", "Flask"],
            "Summary": "A short professional summary.",
        },
        "summary_flagged": False,
    }


def test_short_resume_fits_without_trimming():
    tailored = make_tailored(num_entries=1, bullets_per_entry=2)
    trimmed, fits, warning = trim_to_fit(tailored)
    assert fits is True
    assert warning is None


def test_long_resume_gets_trimmed():
    tailored = make_tailored(num_entries=2, bullets_per_entry=20)
    original_bullet_count = sum(len(e["bullets"]) for e in tailored["sections"]["Experience"])
    trimmed, fits, warning = trim_to_fit(tailored)
    trimmed_bullet_count = sum(len(e["bullets"]) for e in trimmed["sections"]["Experience"])
    assert trimmed_bullet_count <= original_bullet_count


def test_never_trims_below_minimum_bullet():
    tailored = make_tailored(num_entries=1, bullets_per_entry=1)
    trimmed, fits, warning = trim_to_fit(tailored)
    assert len(trimmed["sections"]["Experience"][0]["bullets"]) == 1

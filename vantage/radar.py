"""
radar.py — shapes category scores into a 5-axis radar dataset.

Why a radar over a flat "missing skills" list: missing one Docker mention
and missing an entire cloud/DevOps category are not the same problem, but
a flat tag list renders them identically. Grouping into fixed categories
and plotting required-vs-matched makes the *breadth* of a gap visible at
a glance, not just its length.
"""

CATEGORIES = [
    "Languages & Frameworks",
    "Cloud & DevOps",
    "Data & AI/ML",
    "Tools & Practices",
    "Domain / Soft Skills",
]

_DEFAULT_CATEGORY = {"required": 0, "matched": 0}


def build_radar_dataset(category_scores) -> list:
    """category_scores: optional dict of {category_name: {"required": int, "matched": int}}
    from the fit engine. Missing/unknown categories are filled at zero
    rather than omitted, so the chart always renders all 5 axes."""
    category_scores = category_scores or {}
    dataset = []
    for cat in CATEGORIES:
        raw = category_scores.get(cat, _DEFAULT_CATEGORY)
        required = max(0, int(raw.get("required", 0) or 0))
        matched = max(0, min(int(raw.get("matched", 0) or 0), required if required else int(raw.get("matched", 0) or 0)))
        pct = round((matched / required) * 100) if required else (100 if matched == 0 else 100)
        dataset.append({
            "category": cat,
            "required": required,
            "matched": matched,
            "pct": pct,
        })
    return dataset

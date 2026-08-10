from vantage.radar import build_radar_dataset, CATEGORIES


def test_all_categories_present_even_when_missing():
    dataset = build_radar_dataset({})
    assert len(dataset) == len(CATEGORIES)
    assert all(d["required"] == 0 for d in dataset)


def test_partial_category_scores_fill_defaults():
    dataset = build_radar_dataset({
        "Cloud & DevOps": {"required": 4, "matched": 2},
    })
    cloud = next(d for d in dataset if d["category"] == "Cloud & DevOps")
    assert cloud["required"] == 4
    assert cloud["matched"] == 2
    assert cloud["pct"] == 50


def test_matched_never_exceeds_required():
    dataset = build_radar_dataset({
        "Languages & Frameworks": {"required": 2, "matched": 9},
    })
    lang = next(d for d in dataset if d["category"] == "Languages & Frameworks")
    assert lang["matched"] <= lang["required"]

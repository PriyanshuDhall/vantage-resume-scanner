"""
Regression test for a reported bug ("tailored resume is not
downloading"): /tailor-resume/pdf previously shared its rate-limit
budget with /tailor-resume, even though PDF export makes zero OpenAI
calls. Exhausting the tailoring budget (e.g. by trying a few tailoring
attempts) made the download button fail for a reason unrelated to
downloading at all. This proves the two are now on separate budgets.
"""

import app as appmod

FAKE_TAILORED = {
    "header_lines": ["Aman Dangi", "aman@example.com"],
    "sections": {
        "Experience": [{
            "title": "Software Developer", "org": "Butterfly Infotech", "dates": "2026 -- Present",
            "bullets": [{"text": "Built internal tools.", "original": "Built internal tools.",
                         "status": "kept", "source_index": 0}],
        }],
        "Skills": ["Python"],
        "Summary": "",
    },
}


def test_exhausting_tailor_limiter_does_not_block_pdf_export():
    client = appmod.app.test_client()
    appmod.tailor_limiter.reset("127.0.0.1")
    appmod.pdf_export_limiter.reset("127.0.0.1")

    # Exhaust the tailor endpoint's own limiter (6/min) with bad requests
    # — cheap, no OpenAI calls needed since validation fails first.
    for _ in range(appmod.tailor_limiter.max_requests):
        client.post("/tailor-resume", json={})  # missing fields -> fast 400, still counts against the limiter
    blocked = client.post("/tailor-resume", json={})
    assert blocked.status_code == 429  # confirms the tailor budget really is exhausted

    # PDF export must still work — it's on its own separate budget now.
    pdf_resp = client.post("/tailor-resume/pdf", json={
        "tailored": FAKE_TAILORED, "candidate_name": "Aman Dangi", "role_title": "Developer",
    })
    assert pdf_resp.status_code == 200
    assert pdf_resp.content_type == "application/pdf"


def test_pdf_export_has_its_own_generous_limit():
    client = appmod.app.test_client()
    appmod.pdf_export_limiter.reset("127.0.0.1")
    for _ in range(appmod.pdf_export_limiter.max_requests):
        resp = client.post("/tailor-resume/pdf", json={
            "tailored": FAKE_TAILORED, "candidate_name": "Aman Dangi", "role_title": "Developer",
        })
        assert resp.status_code == 200
    blocked = client.post("/tailor-resume/pdf", json={
        "tailored": FAKE_TAILORED, "candidate_name": "Aman Dangi", "role_title": "Developer",
    })
    assert blocked.status_code == 429

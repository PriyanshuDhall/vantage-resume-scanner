"""
Tests for the RAG resource-recommendation pipeline. Embeddings and chat
completions are mocked (no live OpenAI calls, consistent with the rest
of the suite) — what's under test is the retrieval logic (cosine
similarity ranking) and the grounding guarantee (every returned URL
traces back to RESOURCE_CORPUS, never to the model).
"""

from unittest.mock import patch

import pytest

from vantage import resource_rag
from vantage.resource_rag import (
    _cosine_similarity,
    retrieve_resources,
    generate_grounded_recommendations,
    RESOURCE_CORPUS,
    DEFAULT_RESOURCES,
)


@pytest.fixture(autouse=True)
def _reset_embedding_cache():
    resource_rag.reset_cache()
    yield
    resource_rag.reset_cache()


def test_cosine_similarity_identical_vectors_is_one():
    assert _cosine_similarity([1, 0, 0], [1, 0, 0]) == pytest.approx(1.0)


def test_cosine_similarity_orthogonal_vectors_is_zero():
    assert _cosine_similarity([1, 0], [0, 1]) == pytest.approx(0.0)


def test_cosine_similarity_handles_zero_vector_without_crashing():
    assert _cosine_similarity([0, 0, 0], [1, 2, 3]) == 0.0


def _fake_embed_texts_factory(query_vector, corpus_vectors_by_id):
    """Builds a fake _embed_texts that returns deterministic vectors
    keyed by matching input text to a resource id substring, so
    similarity ranking is fully controllable in tests."""
    def _fake(texts):
        out = []
        for t in texts:
            matched = False
            for rid, vec in corpus_vectors_by_id.items():
                if rid in t:
                    out.append(vec)
                    matched = True
                    break
            if not matched:
                out.append(query_vector)
        return out
    return _fake


def test_retrieve_resources_returns_only_real_corpus_entries():
    """Whatever ranking comes back, every entry must be a literal object
    from RESOURCE_CORPUS — retrieval can only select, never invent."""
    fake_vectors = {r["id"]: [1.0, float(i)] for i, r in enumerate(RESOURCE_CORPUS)}
    with patch.object(resource_rag, "_embed_texts") as mock_embed:
        def side_effect(texts):
            if len(texts) == 1 and texts[0] == "LangChain, RAG":
                return [[1.0, 0.0]]
            return [fake_vectors[r["id"]] for r in RESOURCE_CORPUS]
        mock_embed.side_effect = side_effect
        results = retrieve_resources("LangChain, RAG", top_k=3)

    assert len(results) == 3
    corpus_ids = {r["id"] for r in RESOURCE_CORPUS}
    for r in results:
        assert r["id"] in corpus_ids
        assert r in RESOURCE_CORPUS


def test_retrieve_resources_empty_query_returns_empty():
    assert retrieve_resources("") == []
    assert retrieve_resources(None) == []


def test_generate_grounded_recommendations_falls_back_on_embedding_failure():
    with patch.object(resource_rag, "_embed_texts", side_effect=RuntimeError("boom")):
        result = generate_grounded_recommendations(["Docker"], "")
    assert result == DEFAULT_RESOURCES


def test_generate_grounded_recommendations_notes_only_cover_retrieved_ids():
    """The model is only ever asked to annotate the retrieved set — this
    test proves a note for an id NOT in the retrieved set is silently
    ignored, never smuggled into the output as an extra resource."""
    retrieved_subset = RESOURCE_CORPUS[:2]

    def fake_embed(texts):
        return [[1.0, 0.0] for _ in texts]

    class _FakeMsg:
        def __init__(self, content):
            self.content = content

    class _FakeChoice:
        def __init__(self, content):
            self.message = _FakeMsg(content)

    class _FakeResp:
        def __init__(self, content):
            self.choices = [_FakeChoice(content)]

    import json
    fake_json = json.dumps({
        "notes": [
            {"id": retrieved_subset[0]["id"], "note": "Directly relevant."},
            {"id": "not-a-real-id-the-model-made-up", "note": "Should be ignored."},
        ]
    })

    with patch.object(resource_rag, "retrieve_resources", return_value=retrieved_subset), \
         patch.object(resource_rag, "_get_client") as mock_client:
        mock_client.return_value.chat.completions.create.return_value = _FakeResp(fake_json)
        result = generate_grounded_recommendations(["Docker"], "")

    assert len(result) == 2
    urls = {r["url"] for r in result}
    assert urls == {retrieved_subset[0]["url"], retrieved_subset[1]["url"]}
    assert result[0]["note"] == "Directly relevant."
    assert result[1]["note"] == ""  # no note was generated for this one — left blank, not fabricated


def test_generate_grounded_recommendations_survives_generation_failure():
    """If the note-writing step fails, the real retrieved links still
    come back — just without notes. A degraded result, never a crash."""
    retrieved_subset = RESOURCE_CORPUS[:2]
    with patch.object(resource_rag, "retrieve_resources", return_value=retrieved_subset), \
         patch.object(resource_rag, "_get_client") as mock_client:
        mock_client.return_value.chat.completions.create.side_effect = RuntimeError("boom")
        result = generate_grounded_recommendations(["Docker"], "")

    assert len(result) == 2
    assert all(r["note"] == "" for r in result)
    assert all(r["url"] in {e["url"] for e in RESOURCE_CORPUS} for r in result)

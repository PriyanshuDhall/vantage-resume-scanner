"""
resource_rag.py — Retrieval-Augmented recommendation of verified
learning resources for a diagnosed skill gap.

Why RAG specifically fits here: the standing rule for this feature has
always been "no LLM-invented URLs, ever" (see the corpus below and the
old keyword-matching version this replaces). A model asked to "suggest a
good tutorial for X" will happily generate a plausible-looking but
sometimes broken or nonexistent URL, because it's recalling from
parametric memory, not looking anything up. RAG is the direct fix for
exactly that failure mode: retrieval grounds the output in a small,
fixed, hand-verified corpus, and the model is only ever asked to explain
*why* something already retrieved is relevant — never to supply a link
itself.

Pipeline:
1. RESOURCE_CORPUS — a fixed, hand-curated list of real resources (same
   verified links the old keyword-matching version used), each with a
   fuller description written for embedding quality rather than for
   display.
2. Corpus embeddings are computed once per process, via OpenAI's
   embeddings API, and cached in memory — the corpus is small and
   static, so this is a one-time cost per process, not per request.
3. At query time, the diagnosed gap (missing skills + suggested project
   idea) is embedded once and compared against every corpus embedding
   via cosine similarity; the top-k matches are retrieved.
4. The retrieved resources — and only those — are passed to the model,
   which writes one grounded sentence per resource on why it's relevant
   to this specific gap. Every URL in the final output traces back to
   RESOURCE_CORPUS; none of them ever pass through model generation.

Falls back to a small fixed default list if embeddings/generation fail
for any reason (rate limit, network, bad key) — same fallback philosophy
as fit_engine.py and resume_tailor.py elsewhere in this codebase: a
degraded-but-safe result, never a crash, never an invented link.
"""

import json
import math
import os
import re

from openai import OpenAI

EMBED_MODEL = os.environ.get("VANTAGE_EMBED_MODEL", "text-embedding-3-small")
CHAT_MODEL = os.environ.get("VANTAGE_MODEL", "gpt-4o-mini")

_client = None
_corpus_embeddings = None  # lazily computed once per process, then cached


def _get_client():
    global _client
    if _client is None:
        _client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))
    return _client


def reset_cache():
    """Test/dev hook to force corpus embeddings to be recomputed."""
    global _corpus_embeddings
    _corpus_embeddings = None


RESOURCE_CORPUS = [
    {"id": "langgraph-docs", "label": "LangGraph official docs",
     "url": "https://langchain-ai.github.io/langgraph/",
     "description": "Official documentation for LangGraph, a framework for building stateful, "
                     "multi-step LLM agent workflows and graphs."},
    {"id": "langgraph-repo", "label": "LangGraph GitHub repo",
     "url": "https://github.com/langchain-ai/langgraph",
     "description": "Source code and examples for the LangGraph agent orchestration framework."},
    {"id": "langgraph-agent-tutorial", "label": "LangGraph agent tutorial",
     "url": "https://langchain-ai.github.io/langgraph/tutorials/introduction/",
     "description": "Tutorial for building autonomous multi-step agents with LangGraph, covering "
                     "tool calling, state, and control flow."},
    {"id": "langchain-docs", "label": "LangChain official docs",
     "url": "https://python.langchain.com/docs/introduction/",
     "description": "Official documentation for LangChain, a framework for building LLM "
                     "applications, chains, and agents in Python."},
    {"id": "langchain-repo", "label": "LangChain GitHub repo",
     "url": "https://github.com/langchain-ai/langchain",
     "description": "Source code for the LangChain framework covering chains, agents, memory, "
                     "and tool integrations."},
    {"id": "langchain-rag", "label": "LangChain RAG tutorial",
     "url": "https://python.langchain.com/docs/tutorials/rag/",
     "description": "Step-by-step tutorial for building a Retrieval-Augmented Generation pipeline "
                     "with document loading, embeddings, vector stores, and retrieval chains."},
    {"id": "react-native-docs", "label": "React Native official docs",
     "url": "https://reactnative.dev/docs/getting-started",
     "description": "Official getting-started guide for React Native, a framework for building "
                     "cross-platform mobile apps with JavaScript."},
    {"id": "docker-docs", "label": "Docker official docs",
     "url": "https://docs.docker.com/get-started/",
     "description": "Official documentation for Docker containerization, images, Dockerfiles, "
                     "and container orchestration basics."},
    {"id": "k8s-docs", "label": "Kubernetes official docs",
     "url": "https://kubernetes.io/docs/tutorials/kubernetes-basics/",
     "description": "Official Kubernetes basics tutorial covering pods, deployments, services, "
                     "and cluster orchestration."},
    {"id": "aws-docs", "label": "AWS free tier + docs",
     "url": "https://docs.aws.amazon.com/",
     "description": "Official AWS documentation and free-tier resources covering cloud compute, "
                     "storage, and deployment services."},
    {"id": "fastapi-docs", "label": "FastAPI official docs",
     "url": "https://fastapi.tiangolo.com/",
     "description": "Official documentation for FastAPI, a modern Python web framework for "
                     "building APIs with automatic validation and interactive docs."},
    {"id": "flask-docs", "label": "Flask official docs",
     "url": "https://flask.palletsprojects.com/",
     "description": "Official documentation for Flask, a lightweight Python web framework for "
                     "building web applications and APIs."},
    {"id": "chroma-docs", "label": "ChromaDB docs",
     "url": "https://docs.trychroma.com/",
     "description": "Official documentation for ChromaDB, an open-source embedding/vector "
                     "database used for semantic search and RAG pipelines."},
    {"id": "postgres-tutorial", "label": "PostgreSQL tutorial",
     "url": "https://www.postgresqltutorial.com/",
     "description": "SQL and PostgreSQL database tutorial covering queries, joins, indexing, "
                     "and schema design."},
    {"id": "pytest-docs", "label": "pytest docs",
     "url": "https://docs.pytest.org/",
     "description": "Official documentation for pytest, a Python testing framework covering "
                     "fixtures, mocking, and test organization."},
    {"id": "openai-embeddings-guide", "label": "OpenAI embeddings guide",
     "url": "https://platform.openai.com/docs/guides/embeddings",
     "description": "Official guide to generating and using text embeddings for semantic "
                     "search, clustering, and retrieval-augmented generation."},
]

DEFAULT_RESOURCES = [
    {"label": "freeCodeCamp (search tutorials)", "url": "https://www.freecodecamp.org/news/search/", "note": ""},
    {"label": "GitHub topic search", "url": "https://github.com/topics", "note": ""},
]


def _cosine_similarity(a, b) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


def _embed_texts(texts):
    client = _get_client()
    response = client.embeddings.create(model=EMBED_MODEL, input=texts)
    return [d.embedding for d in response.data]


def _get_corpus_embeddings():
    global _corpus_embeddings
    if _corpus_embeddings is None:
        texts = [f"{r['label']}: {r['description']}" for r in RESOURCE_CORPUS]
        _corpus_embeddings = _embed_texts(texts)
    return _corpus_embeddings


def retrieve_resources(query_text: str, top_k: int = 4) -> list:
    """Embeds query_text and returns the top_k most semantically similar
    entries from RESOURCE_CORPUS by cosine similarity. Returns real
    corpus entries directly — never model-generated."""
    if not query_text or not query_text.strip():
        return []
    query_embedding = _embed_texts([query_text])[0]
    corpus_embeddings = _get_corpus_embeddings()
    scored = [
        (idx, _cosine_similarity(query_embedding, emb))
        for idx, emb in enumerate(corpus_embeddings)
    ]
    scored.sort(key=lambda x: x[1], reverse=True)
    return [RESOURCE_CORPUS[idx] for idx, _score in scored[:top_k]]


SUMMARY_SYSTEM_PROMPT = """You write one short sentence per learning \
resource explaining why it's relevant to a specific skill gap. You will \
be given a skill gap description and a numbered list of resources (each \
with an id, title, and description). For EACH resource in the list, \
write exactly one sentence connecting it to the gap. Do not invent a \
URL. Do not mention any resource that isn't in the given list. Do not \
add resources that weren't given to you.

Return ONLY strict JSON, no prose, no fences:
{"notes": [{"id": "<resource id>", "note": "<one sentence>"}, ...]}"""


def _extract_json(raw: str) -> dict:
    raw = raw.strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.M).strip()
    return json.loads(raw)


def generate_grounded_recommendations(missing_skills, project_idea: str, top_k: int = 4) -> list:
    """The full RAG pipeline: retrieve real, verified resources for this
    specific gap, then ask the model to write a short grounded note per
    resource. Returns [{"label", "url", "note"}, ...]. Falls back to a
    small fixed default list (still real, still safe) if retrieval or
    generation fails for any reason — a degraded result is fine here;
    an invented URL is not."""
    query_text = ", ".join(missing_skills or [])
    if project_idea:
        query_text = f"{query_text}. Project idea: {project_idea}" if query_text else project_idea

    try:
        retrieved = retrieve_resources(query_text, top_k=top_k)
    except Exception:
        return DEFAULT_RESOURCES

    if not retrieved:
        return DEFAULT_RESOURCES

    notes_by_id = {}
    try:
        client = _get_client()
        resource_list_str = "\n".join(
            f"[{r['id']}] {r['label']}: {r['description']}" for r in retrieved
        )
        response = client.chat.completions.create(
            model=CHAT_MODEL,
            temperature=0.2,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": SUMMARY_SYSTEM_PROMPT},
                {"role": "user", "content": f"SKILL GAP: {query_text}\n\nRESOURCES:\n{resource_list_str}"},
            ],
        )
        raw = response.choices[0].message.content or "{}"
        data = _extract_json(raw)
        notes_by_id = {
            n.get("id"): n.get("note")
            for n in data.get("notes", [])
            if isinstance(n, dict) and n.get("id")
        }
    except Exception:
        pass  # notes are a nice-to-have; the real, verified links still return either way

    return [
        {"label": r["label"], "url": r["url"], "note": notes_by_id.get(r["id"], "")}
        for r in retrieved
    ]

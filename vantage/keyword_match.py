"""
keyword_match.py — a deterministic, TF-weighted literal-keyword-overlap
score, blended into fit_engine.analyze_fit's match_score.

ROOT-CAUSE NOTE (bug report: "tailored resume re-scores identically to
the original"):

Investigation ruled out caching/session state first — there is none in
this codebase (grep confirms no cache/session/memoize/lru_cache anywhere
in app.py or vantage/, and analyze_fit() makes a fresh chat.completions
request on every call with no de-duplication). There is also no
PDF-upload/re-extraction step to investigate: this app only accepts
pasted plain text, never a re-uploaded PDF, so a "PDF text extraction
failing silently" root cause does not apply to this codebase.

The actual root cause is architectural, not a bug in the retrying sense:
1. resume_tailor.py is deliberately forbidden from inventing new skills
   or facts (see its module docstring) — it can only reword and
   reprioritize content that was already present. So a "before vs. after
   tailoring" pair often has the *same* underlying skills/facts and only
   differs in phrasing.
2. The old match_score was a single raw LLM judgment. LLMs reasoning
   holistically about "is this a good fit" frequently return the same
   rounded integer for two resumes that differ only in wording, because
   the judgment is coarse by nature — it isn't diffing text token by
   token.

Together, that means a real (if modest) tailoring pass could legitimately
produce an unchanged score under the old scoring, which reads to a user
as "tailoring did nothing" even when the wording genuinely shifted toward
the JD's own vocabulary.

The fix here is NOT to weaken the zero-fabrication rule to let tailoring
invent new skills just to move a number — that would defeat the entire
point of the app. Instead, this module adds a scoring signal that is
*specifically* sensitive to the kind of change tailoring is allowed to
make: literal keyword/phrase overlap with the JD. Rewording a bullet from
"content management platforms" to "WordPress" (when WordPress was already
a real, present skill) is exactly the kind of legitimate tailoring this
rewards. fit_engine.py blends this with the LLM's holistic score so a
real wording shift is now guaranteed to move the final number, and the
two components are returned separately (`score_breakdown`) so they can be
inspected independently rather than trusting one opaque figure.
"""

import re
from collections import Counter

# British/American spelling pairs common in Indian job postings and in
# GPT-family rewrites — this is the direct fix for a reported bug: a
# tailored bullet reworded "generalisability" (British, as written in an
# Indian JD) to "generalizability" (American, the model's default), and
# the literal keyword match was silently lost even though the word means
# exactly the same thing. Indian JDs skew British-spelled; GPT rewrites
# skew American-spelled — that mismatch is systematic, not a one-off, so
# it's handled here as a normalization step rather than patched per-word.
_BRITISH_TO_AMERICAN = {
    "generalisability": "generalizability", "generalise": "generalize",
    "generalised": "generalized", "generalising": "generalizing",
    "optimise": "optimize", "optimised": "optimized", "optimising": "optimizing",
    "optimisation": "optimization",
    "organise": "organize", "organised": "organized", "organising": "organizing",
    "organisation": "organization", "organisations": "organizations",
    "specialise": "specialize", "specialised": "specialized", "specialising": "specializing",
    "specialisation": "specialization",
    "utilise": "utilize", "utilised": "utilized", "utilising": "utilizing",
    "utilisation": "utilization",
    "analyse": "analyze", "analysed": "analyzed", "analysing": "analyzing",
    "prioritise": "prioritize", "prioritised": "prioritized", "prioritising": "prioritizing",
    "customise": "customize", "customised": "customized", "customising": "customizing",
    "realise": "realize", "realised": "realized", "realising": "realizing",
    "recognise": "recognize", "recognised": "recognized", "recognising": "recognizing",
    "standardise": "standardize", "standardised": "standardized",
    "synthesise": "synthesize", "synthesised": "synthesized",
    "visualise": "visualize", "visualised": "visualized", "visualising": "visualizing",
    "modernise": "modernize", "modernised": "modernized",
    "capitalise": "capitalize", "capitalised": "capitalized",
    "colour": "color", "colours": "colors", "colourful": "colorful",
    "behaviour": "behavior", "behaviours": "behaviors", "behavioural": "behavioral",
    "labour": "labor", "favour": "favor", "favourite": "favorite",
    "neighbour": "neighbor", "honour": "honor", "rumour": "rumor",
    "centre": "center", "centres": "centers",
    "programme": "program", "programmes": "programs",
    "licence": "license", "defence": "defense", "offence": "offense",
    "practise": "practice", "practised": "practiced",
    "travelling": "traveling", "travelled": "traveled", "traveller": "traveler",
    "modelling": "modeling", "modelled": "modeled",
    "cancelled": "canceled", "cancelling": "canceling",
    "fulfil": "fulfill", "fulfilment": "fulfillment",
    "grey": "gray", "cheque": "check", "catalogue": "catalog",
    "dialogue": "dialog", "analogue": "analog",
    "enrolment": "enrollment", "skilful": "skillful",
}


def _normalize_spelling(text: str) -> str:
    """Normalizes common British spellings to American equivalents so
    literal keyword matching isn't spelling-sensitive. Applied to both
    JD and resume text identically before tokenizing, so the comparison
    stays symmetric regardless of which side used which spelling."""
    def _sub(m):
        word = m.group(0)
        replacement = _BRITISH_TO_AMERICAN.get(word.lower())
        if replacement is None:
            return word
        if word[0].isupper():
            replacement = replacement[0].upper() + replacement[1:]
        return replacement

    pattern = r"\b(" + "|".join(re.escape(w) for w in _BRITISH_TO_AMERICAN) + r")\b"
    return re.sub(pattern, _sub, text, flags=re.I)

STOPWORDS = {
    "a", "an", "the", "and", "or", "but", "if", "then", "so", "as", "at",
    "by", "for", "from", "in", "into", "of", "on", "onto", "to", "with",
    "within", "without", "is", "are", "was", "were", "be", "been", "being",
    "has", "have", "had", "do", "does", "did", "will", "would", "should",
    "can", "could", "may", "might", "must", "shall", "this", "that",
    "these", "those", "it", "its", "we", "you", "your", "our", "they",
    "he", "she", "his", "her", "them", "i", "me", "my", "not", "no",
    "about", "across", "after", "against", "along", "among", "around",
    "before", "behind", "below", "beneath", "beside", "between", "beyond",
    "during", "except", "inside", "near", "outside", "over", "since",
    "through", "throughout", "toward", "towards", "under", "until", "up",
    "upon", "vs", "via", "who", "whom", "which", "what", "when", "where",
    "why", "how", "all", "any", "both", "each", "few", "more", "most",
    "other", "some", "such", "only", "own", "same", "than", "too", "very",
    "just", "also", "etc", "role", "job", "work", "team", "years", "year",
    "strong", "good", "excellent", "ability", "experience", "experienced",
    "knowledge", "understanding", "skills", "skill", "including", "required",
    "preferred", "plus", "must", "nice", "have", "looking", "candidate",
}

TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9+.#/-]{1,}")


def _tokenize(text: str) -> list:
    return [t.lower() for t in TOKEN_RE.findall(text or "")]


def _candidate_phrases(text: str) -> Counter:
    """Extracts single-word and two-word candidate keyword phrases from
    text, excluding stopwords, with a TF count for weighting.

    Two-word phrases are only kept if they occur more than once (i.e.
    the JD actually repeats the phrase, which is a real signal of
    emphasis). A one-off adjacency between two unrelated non-stopword
    words after stopword removal ("developer elementor" from "developer
    with strong Elementor") is noise, not a phrase — keeping every
    single-occurrence bigram was diluting the score with junk terms that
    could never realistically match resume text."""
    tokens = [t for t in _tokenize(text) if t not in STOPWORDS and len(t) > 1]
    unigram_counts = Counter(tokens)
    bigram_counts = Counter()
    for i in range(len(tokens) - 1):
        bigram_counts[f"{tokens[i]} {tokens[i + 1]}"] += 1

    counts = Counter(unigram_counts)
    for phrase, n in bigram_counts.items():
        if n >= 2:
            counts[phrase] = n
    return counts


def keyword_overlap_score(resume_text: str, job_description: str) -> dict:
    """Returns {"score": 0-100, "matched": [...], "missing": [...]}.

    JD candidate phrases are extracted and TF-weighted (a term mentioned
    repeatedly in the JD counts more), then checked for literal,
    case-insensitive, word-boundary presence in the resume text. Score is
    the weighted fraction of JD-keyword "mass" found in the resume.
    Deliberately blind to synonyms — that asymmetry is what makes it a
    useful complement to the LLM's holistic judgment rather than a
    replacement for it.
    """
    jd_counts = _candidate_phrases(_normalize_spelling(job_description))
    if not jd_counts:
        return {"score": 0, "matched": [], "missing": []}

    resume_lower = _normalize_spelling(resume_text or "").lower()

    # Keep the top ~40 JD phrases by weight so single-occurrence noise
    # doesn't dilute the score as much as clearly-emphasized JD terms.
    top_terms = [t for t, _ in jd_counts.most_common(40)]

    matched, missing = [], []
    matched_weight = 0
    total_weight = 0

    for term in top_terms:
        weight = jd_counts[term]
        total_weight += weight
        pattern = r"\b" + re.escape(term) + r"\b"
        if re.search(pattern, resume_lower):
            matched.append(term)
            matched_weight += weight
        else:
            missing.append(term)

    score = round((matched_weight / total_weight) * 100) if total_weight else 0
    return {"score": max(0, min(100, score)), "matched": matched, "missing": missing}

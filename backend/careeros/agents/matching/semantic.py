"""Deterministic sparse TF-IDF + career-ontology semantic similarity helper."""

from __future__ import annotations

import math
import re
from collections import Counter


# Curated role & skill synonym expansion for early-career Data/AI/ML/RAG matching
_ONTOLOGY_EXPANSIONS: dict[str, tuple[str, ...]] = {
    "genai": ("generative ai", "llm", "rag", "langchain", "langgraph", "prompt", "agentic"),
    "generative": ("genai", "llm", "rag", "transformers"),
    "llm": (
        "large language model",
        "genai",
        "rag",
        "openai",
        "anthropic",
        "huggingface",
        "finetuning",
    ),
    "rag": ("retrieval", "vector", "faiss", "pgvector", "qdrant", "chromadb", "embeddings", "llm"),
    "ml": ("machine learning", "scikit-learn", "pytorch", "tensorflow", "xgboost", "modeling"),
    "machine": ("ml", "scikit-learn", "deep learning"),
    "data": ("sql", "pandas", "numpy", "analytics", "statistics", "etl", "python"),
    "analyst": ("sql", "excel", "power bi", "tableau", "dashboard", "a/b testing"),
    "scientist": ("statistics", "modeling", "scikit-learn", "experimentation", "python"),
    "fastapi": ("api", "python", "rest", "backend", "microservices"),
}

_TOKEN_RE = re.compile(r"[a-z0-9+#./-]{2,}")


def tokenize_with_ontology(text: str) -> list[str]:
    """Tokenize text and conservatively expand known technical role/skill synonyms."""
    raw_tokens = _TOKEN_RE.findall((text or "").lower())
    expanded: list[str] = []
    for tok in raw_tokens:
        expanded.append(tok)
        if tok in _ONTOLOGY_EXPANSIONS:
            for syn in _ONTOLOGY_EXPANSIONS[tok]:
                expanded.extend(_TOKEN_RE.findall(syn))
    return expanded


def compute_corpus_semantic_scores(profile_text: str, job_texts: list[str]) -> list[float]:
    """Compute TF-IDF cosine similarity (0.0 - 1.0) between profile and each job description."""
    if not job_texts or not profile_text.strip():
        return [0.0 for _ in job_texts]

    docs_tokens = [tokenize_with_ontology(profile_text)] + [
        tokenize_with_ontology(jt) for jt in job_texts
    ]
    n_docs = len(docs_tokens)
    df: Counter[str] = Counter()
    for toks in docs_tokens:
        df.update(set(toks))

    # Work only on nonzero terms. Dense per-job vocab vectors scale poorly as the feed grows.
    idf = {term: math.log((1 + n_docs) / (1 + freq)) + 1 for term, freq in df.items()}

    def normalized(tokens):
        weights = {t: n * idf[t] for t, n in Counter(tokens).items()}
        norm = math.sqrt(sum(w * w for w in weights.values())) or 1
        return {key: value / norm for key, value in weights.items()}

    profile = normalized(docs_tokens[0])
    return [
        min(1.0, sum(profile.get(t, 0) * w for t, w in normalized(tokens).items()))
        for tokens in docs_tokens[1:]
    ]

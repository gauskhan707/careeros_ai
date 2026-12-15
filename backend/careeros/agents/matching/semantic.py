"""Deterministic NumPy TF-IDF + career-ontology semantic similarity helper."""

from __future__ import annotations

import math
import re
from collections import Counter

import numpy as np

# Curated role & skill synonym expansion for early-career Data/AI/ML/RAG matching
_ONTOLOGY_EXPANSIONS: dict[str, tuple[str, ...]] = {
    "genai": ("generative ai", "llm", "rag", "langchain", "langgraph", "prompt", "agentic"),
    "generative": ("genai", "llm", "rag", "transformers"),
    "llm": ("large language model", "genai", "rag", "openai", "anthropic", "huggingface", "finetuning"),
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

    vocab = {term: idx for idx, term in enumerate(df.keys())}
    if not vocab:
        return [0.0 for _ in job_texts]

    def _vec(toks: list[str]) -> np.ndarray:
        counts = Counter(toks)
        arr = np.zeros(len(vocab), dtype=np.float64)
        total = max(1, len(toks))
        for term, cnt in counts.items():
            idx = vocab.get(term)
            if idx is not None:
                idf = math.log((1.0 + n_docs) / (1.0 + df[term])) + 1.0
                arr[idx] = (cnt / total) * idf
        norm = float(np.linalg.norm(arr))
        return arr / norm if norm > 0 else arr

    p_vec = _vec(docs_tokens[0])
    scores: list[float] = []
    for j_toks in docs_tokens[1:]:
        j_vec = _vec(j_toks)
        sim = float(np.dot(p_vec, j_vec))
        scores.append(max(0.0, min(1.0, sim)))
    return scores

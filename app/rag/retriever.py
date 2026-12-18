"""
Hybrid Dense Vector + Sparse BM25 Retriever with Reciprocal Rank Fusion (app/rag/retriever.py).

Combines normalized dense feature-hashing cosine vector retrieval (NumPy) with exact lexical
keyword matching (BM25Okapi) using Reciprocal Rank Fusion (RRF) so both natural-language
emergency queries and exact regulatory codes (e.g., OISD-STD-116, AR-AFFF) retrieve accurately.
"""

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from rank_bm25 import BM25Okapi

from app.rag.chunker import SOPChunk, load_and_chunk_sop_directory

TOKEN_PATTERN = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")

STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "how",
        "in",
        "into",
        "is",
        "it",
        "must",
        "of",
        "on",
        "or",
        "should",
        "such",
        "that",
        "the",
        "to",
        "what",
        "when",
        "where",
        "which",
        "with",
    }
)


def _tokenize(text: str) -> list[str]:
    """Lowercase alphanumeric + hyphenated regulatory code tokenizer excluding stopwords."""
    return [tok for tok in TOKEN_PATTERN.findall(text.lower()) if tok not in STOPWORDS]


def _embed_texts(texts: list[str], dim: int = 256) -> np.ndarray:
    """Compute L2-normalized 256-dim signed feature-hashing dense embeddings."""
    matrix = np.zeros((len(texts), dim), dtype=np.float64)
    for row_idx, doc in enumerate(texts):
        for tok in _tokenize(doc):
            digest = hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest()
            col_idx = int.from_bytes(digest[:4], "little") % dim
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            matrix[row_idx, col_idx] += sign
        norm = float(np.linalg.norm(matrix[row_idx]))
        if norm > 0.0:
            matrix[row_idx] /= norm
    return matrix


@dataclass(frozen=True)
class RetrievedSOPChunk:
    """Retrieved SOP passage paired with hybrid RRF and lexical overlap scores."""

    chunk: SOPChunk
    rrf_score: float
    bm25_score: float
    vector_distance: float


class HybridSOPRetriever:
    """Thread-safe Dense Vector + BM25 hybrid retriever over NDMA SOP chunks."""

    def __init__(self, chunks: list[SOPChunk], dim: int = 256) -> None:
        self.chunks = chunks
        self.dim = dim
        self._chunk_by_id = {c.chunk_id: c for c in chunks}
        self._doc_matrix: np.ndarray | None = None
        self._bm25: BM25Okapi | None = None

        if self.chunks:
            self._index_chunks()

    def _index_chunks(self) -> None:
        """Build L2-normalized dense vector matrix and sparse BM25Okapi index."""
        corpus_texts = [f"{c.section_title}\n{c.text}" for c in self.chunks]
        self._doc_matrix = _embed_texts(corpus_texts, dim=self.dim)
        tokenized_corpus = [_tokenize(text) for text in corpus_texts]
        self._bm25 = BM25Okapi(tokenized_corpus)

    def retrieve(
        self,
        query: str,
        top_k: int = 3,
        rrf_k: int = 60,
    ) -> list[RetrievedSOPChunk]:
        """Retrieve top-k SOP chunks using Reciprocal Rank Fusion over Vector + BM25 ranks."""
        if not self.chunks or not query.strip() or self._doc_matrix is None or self._bm25 is None:
            return []

        n_candidates = min(len(self.chunks), max(top_k * 2, 6))

        # 1. Dense cosine vector similarity
        q_vec = _embed_texts([query], dim=self.dim)[0]
        similarities = self._doc_matrix @ q_vec
        vec_order = np.argsort(-similarities)[:n_candidates]
        vec_rank_map = {
            self.chunks[int(idx)].chunk_id: rank + 1 for rank, idx in enumerate(vec_order)
        }
        vec_dist_map = {
            self.chunks[int(idx)].chunk_id: float(1.0 - similarities[int(idx)]) for idx in vec_order
        }

        # 2. Sparse lexical retrieval via BM25Okapi
        query_tokens = _tokenize(query)
        bm25_scores = (
            self._bm25.get_scores(query_tokens) if query_tokens else [0.0] * len(self.chunks)
        )
        scored_bm25 = sorted(
            zip([c.chunk_id for c in self.chunks], bm25_scores, strict=True),
            key=lambda item: item[1],
            reverse=True,
        )
        bm25_rank_map = {
            cid: rank + 1 for rank, (cid, score) in enumerate(scored_bm25) if score > 0.0
        }
        bm25_score_map = {cid: float(score) for cid, score in scored_bm25}

        # 3. Reciprocal Rank Fusion (RRF)
        candidate_ids = set(vec_rank_map.keys()) | set(bm25_rank_map.keys())
        fused: list[RetrievedSOPChunk] = []
        for cid in candidate_ids:
            v_rank = vec_rank_map.get(cid, n_candidates + 10)
            b_rank = bm25_rank_map.get(cid, n_candidates + 10)
            rrf_score = (1.0 / (rrf_k + v_rank)) + (1.0 / (rrf_k + b_rank))
            fused.append(
                RetrievedSOPChunk(
                    chunk=self._chunk_by_id[cid],
                    rrf_score=round(rrf_score, 6),
                    bm25_score=round(bm25_score_map.get(cid, 0.0), 4),
                    vector_distance=round(vec_dist_map.get(cid, 1.0), 4),
                )
            )

        fused.sort(key=lambda item: (item.rrf_score, item.bm25_score), reverse=True)
        return fused[:top_k]


def build_default_retriever(sop_dir: Path | str = Path("data/sops")) -> HybridSOPRetriever:
    """Build a HybridSOPRetriever from the default NDMA SOP directory."""
    chunks = load_and_chunk_sop_directory(sop_dir=sop_dir)
    return HybridSOPRetriever(chunks=chunks)

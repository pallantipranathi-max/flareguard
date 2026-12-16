"""
Hybrid Vector + Sparse BM25 Retriever with Reciprocal Rank Fusion (app/rag/retriever.py).

Combines dense semantic retrieval (ChromaDB) with exact lexical keyword matching (BM25Okapi)
using Reciprocal Rank Fusion (RRF) so both natural-language emergency queries and exact
regulatory identifiers (e.g., OISD-STD-116, AR-AFFF, 500m buffer) retrieve accurate SOP chunks.
"""

import hashlib
import math
import re
from dataclasses import dataclass
from pathlib import Path

import chromadb
from chromadb.api.types import Documents, EmbeddingFunction, Embeddings
from rank_bm25 import BM25Okapi

from app.rag.chunker import SOPChunk, load_and_chunk_sop_directory

TOKEN_PATTERN = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def _tokenize(text: str) -> list[str]:
    """Lowercase alphanumeric + hyphenated regulatory code tokenizer."""
    return TOKEN_PATTERN.findall(text.lower())


class DeterministicHashEmbeddingFunction(EmbeddingFunction[Documents]):
    """Lightweight, offline-safe 256-dim signed feature-hashing embedder for ChromaDB."""

    @staticmethod
    def name() -> str:
        return "flareguard-hash-256"

    def __init__(self, dim: int = 256) -> None:
        self.dim = dim

    def __call__(self, input: Documents) -> Embeddings:
        embeddings: Embeddings = []
        for doc in input:
            vec = [0.0] * self.dim
            tokens = _tokenize(doc)
            for tok in tokens:
                digest = hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest()
                idx = int.from_bytes(digest[:4], "little") % self.dim
                sign = 1.0 if (digest[4] & 1) == 0 else -1.0
                vec[idx] += sign
            norm = math.sqrt(sum(v * v for v in vec)) or 1.0
            embeddings.append([v / norm for v in vec])
        return embeddings


@dataclass(frozen=True)
class RetrievedSOPChunk:
    """Retrieved SOP passage paired with hybrid RRF and lexical overlap scores."""

    chunk: SOPChunk
    rrf_score: float
    bm25_score: float
    vector_distance: float


class HybridSOPRetriever:
    """In-memory or persistent ChromaDB + BM25 hybrid retriever over NDMA SOP chunks."""

    def __init__(
        self,
        chunks: list[SOPChunk],
        collection_name: str = "ndma_emergency_sops",
        persist_directory: str | None = None,
    ) -> None:
        self.chunks = chunks
        self._chunk_by_id = {c.chunk_id: c for c in chunks}

        if persist_directory:
            self._client = chromadb.PersistentClient(path=persist_directory)
        else:
            self._client = chromadb.EphemeralClient()

        self._embedder = DeterministicHashEmbeddingFunction(dim=256)
        self._collection = self._client.get_or_create_collection(
            name=collection_name,
            embedding_function=self._embedder,
            metadata={"hnsw:space": "cosine"},
        )

        if self.chunks:
            self._index_chunks()

    def _index_chunks(self) -> None:
        """Upsert all SOP chunks into ChromaDB and build the sparse BM25Okapi index."""
        self._collection.upsert(
            ids=[c.chunk_id for c in self.chunks],
            documents=[f"{c.section_title}\n{c.text}" for c in self.chunks],
            metadatas=[
                {
                    "doc_id": c.doc_id,
                    "source_file": c.source_file,
                    "page_number": c.page_number,
                    "section_title": c.section_title,
                }
                for c in self.chunks
            ],
        )
        tokenized_corpus = [_tokenize(f"{c.section_title} {c.text}") for c in self.chunks]
        self._bm25 = BM25Okapi(tokenized_corpus)

    def retrieve(
        self,
        query: str,
        top_k: int = 3,
        rrf_k: int = 60,
    ) -> list[RetrievedSOPChunk]:
        """Retrieve top-k SOP chunks using Reciprocal Rank Fusion over Vector + BM25 ranks."""
        if not self.chunks or not query.strip():
            return []

        n_candidates = min(len(self.chunks), max(top_k * 2, 6))

        # 1. Dense vector retrieval via ChromaDB
        vec_res = self._collection.query(
            query_texts=[query],
            n_results=n_candidates,
            include=["distances"],
        )
        vec_ids = vec_res["ids"][0] if vec_res["ids"] else []
        vec_distances = vec_res["distances"][0] if vec_res["distances"] else []
        vec_rank_map = {cid: rank + 1 for rank, cid in enumerate(vec_ids)}
        vec_dist_map = dict(zip(vec_ids, vec_distances, strict=True))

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
                    vector_distance=round(float(vec_dist_map.get(cid, 1.0)), 4),
                )
            )

        fused.sort(key=lambda item: (item.rrf_score, item.bm25_score), reverse=True)
        return fused[:top_k]


def build_default_retriever(sop_dir: Path | str = Path("data/sops")) -> HybridSOPRetriever:
    """Build an in-memory HybridSOPRetriever from the default NDMA SOP directory."""
    chunks = load_and_chunk_sop_directory(sop_dir=sop_dir)
    return HybridSOPRetriever(chunks=chunks)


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

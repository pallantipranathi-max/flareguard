"""
Public exports and cached retriever singleton for FlareGuard's citation-grounded Hybrid RAG.
"""

from functools import lru_cache

from app.rag.chunker import SOPChunk, chunk_sop_markdown, load_and_chunk_sop_directory
from app.rag.copilot import (
    ABSTENTION_MESSAGE,
    SOPCitation,
    SOPCopilotResponse,
    query_sop_copilot,
)
from app.rag.retriever import HybridSOPRetriever, RetrievedSOPChunk, build_default_retriever


@lru_cache(maxsize=1)
def get_default_retriever() -> HybridSOPRetriever:
    """Return a cached HybridSOPRetriever initialized over data/sops."""
    return build_default_retriever()


__all__ = [
    "ABSTENTION_MESSAGE",
    "HybridSOPRetriever",
    "RetrievedSOPChunk",
    "SOPChunk",
    "SOPCitation",
    "SOPCopilotResponse",
    "build_default_retriever",
    "chunk_sop_markdown",
    "get_default_retriever",
    "load_and_chunk_sop_directory",
    "query_sop_copilot",
]

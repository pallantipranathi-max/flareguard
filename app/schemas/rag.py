"""
Pydantic v2 request and response schemas for the Citation-Grounded NDMA SOP Copilot.
"""

from pydantic import BaseModel, Field


class SOPQueryRequest(BaseModel):
    """Operator emergency protocol query payload."""

    query: str = Field(..., min_length=3, max_length=500)
    top_k: int = Field(default=3, ge=1, le=8)


class SOPCitationResponse(BaseModel):
    """Page-level source citation returned with grounded SOP answers."""

    chunk_id: str
    doc_id: str
    source_file: str
    page_number: int
    section_title: str
    excerpt: str
    rrf_score: float
    bm25_score: float


class SOPQueryResponse(BaseModel):
    """Structured RAG response with inline citations, abstention status, and telemetry."""

    query: str
    answer: str
    abstained: bool
    citations: list[SOPCitationResponse]
    model_used: str
    latency_ms: float
    prompt_tokens: int
    completion_tokens: int

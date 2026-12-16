"""
Unit and API tests for FlareGuard's citation-grounded Hybrid RAG copilot (app/rag/).
"""

import asyncio

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import app
from app.rag import (
    ABSTENTION_MESSAGE,
    HybridSOPRetriever,
    build_default_retriever,
    chunk_sop_markdown,
    query_sop_copilot,
)

client = TestClient(app)


@pytest.fixture(scope="module")
def default_retriever() -> HybridSOPRetriever:
    """Build the NDMA SOP hybrid retriever once for the test module."""
    return build_default_retriever("data/sops")


def test_page_aware_chunker_preserves_page_numbers() -> None:
    """Verify [PAGE N] markers map chunks to exact page numbers and document IDs."""
    sample_md = (
        "[PAGE 1]\nDocument ID: NDMA-TEST-01 | Authority: NDMA\n"
        "## Section 1: Exclusion Zone\nEstablish a 500-meter exclusion zone immediately.\n"
        "[PAGE 2]\nDocument ID: NDMA-TEST-02 | Authority: OISD\n"
        "## Section 2: Foam Protocol\nDeploy AR-AFFF foam on hydrocarbon solvent fires.\n"
    )
    chunks = chunk_sop_markdown(sample_md, chunk_size=120, chunk_overlap=20)

    assert len(chunks) >= 2
    assert any(c.page_number == 1 and c.doc_id == "NDMA-TEST-01" for c in chunks)
    assert any(c.page_number == 2 and c.doc_id == "NDMA-TEST-02" for c in chunks)


def test_hybrid_retriever_finds_patancheru_chemical_sop(
    default_retriever: HybridSOPRetriever,
) -> None:
    """Verify hybrid Vector + BM25 search retrieves Patancheru chemical evacuation rules."""
    results = default_retriever.retrieve(
        "What is the exclusion perimeter for Patancheru chemical plant fire and AR-AFFF foam?",
        top_k=2,
    )

    assert len(results) == 2
    assert results[0].chunk.doc_id == "NDMA-SOP-CHEM-01"
    assert results[0].chunk.page_number == 1
    assert results[0].rrf_score > 0.0
    assert results[0].bm25_score > 0.5


def test_copilot_abstains_on_ungrounded_off_topic_query(
    default_retriever: HybridSOPRetriever,
) -> None:
    """Verify anti-hallucination guardrail abstains when query has no SOP grounding."""
    cfg = Settings(GROQ_API_KEY="")
    response = asyncio.run(
        query_sop_copilot(
            query="What is the cricket match score in Mumbai yesterday?",
            retriever=default_retriever,
            settings=cfg,
        )
    )

    assert response.abstained is True
    assert response.citations == []
    assert response.answer == ABSTENTION_MESSAGE
    assert response.model_used == "abstention-guardrail"


def test_sop_query_api_endpoint_returns_citations() -> None:
    """Verify POST /api/v1/sop/query returns page-cited SOP guidance and telemetry."""
    res = client.post(
        "/api/v1/sop/query",
        json={"query": "How should refinery crude oil tank fires be contained?", "top_k": 2},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["abstained"] is False
    assert len(body["citations"]) == 2
    assert body["citations"][0]["doc_id"] == "NDMA-SOP-PETRO-02"
    assert body["citations"][0]["page_number"] == 2
    assert body["latency_ms"] >= 0.0

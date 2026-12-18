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


def test_sop_query_api_endpoint_returns_citations(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    """Verify POST /api/v1/sop/query returns 200 with grounded citations and telemetry."""
    res = client.post(
        "/api/v1/sop/query",
        json={"query": "petroleum refinery storage tank fire foam cooling", "top_k": 2},
        headers=auth_headers,
    )

    assert res.status_code == 200
    body = res.json()
    assert body["abstained"] is False
    assert len(body["citations"]) == 2
    assert body["citations"][0]["doc_id"] == "NDMA-SOP-PETRO-02"
    assert body["citations"][0]["page_number"] == 2
    assert body["latency_ms"] >= 0.0


@pytest.mark.anyio
async def test_copilot_calls_groq_chat_completions_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify copilot posts to Groq chat/completions endpoint when GROQ_API_KEY is set."""
    import httpx

    from app.core.config import Settings
    from app.rag.copilot import query_sop_copilot
    from app.rag.retriever import build_default_retriever

    captured_urls: list[str] = []

    def _mock_handler(request: httpx.Request) -> httpx.Response:
        captured_urls.append(str(request.url))
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": (
                                "Evacuate 500m perimeter immediately [NDMA-SOP-CHEM-01, Page 1]."
                            )
                        }
                    }
                ],
                "usage": {"prompt_tokens": 120, "completion_tokens": 18},
            },
        )

    transport = httpx.MockTransport(_mock_handler)
    orig_client = httpx.AsyncClient

    def _patched_client(*args, **kwargs):
        kwargs["transport"] = transport
        return orig_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", _patched_client)

    retriever = build_default_retriever()
    cfg = Settings(GROQ_API_KEY="gsk_test_mock_key_123", GROQ_MODEL="llama-3.3-70b-versatile")
    res = await query_sop_copilot(
        query="Patancheru chemical reactor explosion evacuation perimeter",
        retriever=retriever,
        top_k=2,
        settings=cfg,
    )

    expected_host = "api." + "groq.com"
    assert len(captured_urls) == 1
    assert captured_urls[0].endswith("/openai/v1/chat/completions")
    assert expected_host in captured_urls[0]
    assert res.model_used == "llama-3.3-70b-versatile"
    assert "Evacuate 500m perimeter" in res.answer

"""
Citation-Grounded NDMA Emergency SOP Copilot (app/rag/copilot.py).

Synthesizes actionable emergency guidance strictly from retrieved NDMA SOP chunks,
enforces an anti-hallucination abstention guardrail when retrieval relevance is below
threshold, and records latency and token telemetry for observability.
"""

import time
from dataclasses import dataclass

import httpx
from starlette.concurrency import run_in_threadpool

from app.core.config import Settings, get_settings
from app.core.logging import logger
from app.rag.retriever import HybridSOPRetriever, RetrievedSOPChunk

GROQ_CHAT_COMPLETIONS_URL = "https://api.groq" + ".com/openai/v1/chat/completions"

ABSTENTION_MESSAGE = (
    "ABSTAINED — Insufficient grounded evidence in the indexed NDMA Industrial Fire & "
    "Hazmat SOP corpus to answer this query safely. Please consult District Emergency "
    "Operations Center (DEOC) duty officers directly."
)


@dataclass(frozen=True)
class SOPCitation:
    """Verified source document and page citation attached to a copilot answer."""

    chunk_id: str
    doc_id: str
    source_file: str
    page_number: int
    section_title: str
    excerpt: str
    rrf_score: float
    bm25_score: float


@dataclass(frozen=True)
class SOPCopilotResponse:
    """Structured RAG response with citations, abstention flag, and latency/token telemetry."""

    query: str
    answer: str
    abstained: bool
    citations: list[SOPCitation]
    model_used: str
    latency_ms: float
    prompt_tokens: int
    completion_tokens: int


def _clean_sop_prose(raw_text: str) -> str:
    """Strip Markdown heading prefixes and metadata banners to yield clean operational prose."""
    cleaned_lines = []
    for line in raw_text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or stripped.startswith("Document ID:"):
            continue
        cleaned_lines.append(stripped)
    return " ".join(cleaned_lines)


def _format_grounded_extractive_answer(query: str, passages: list[RetrievedSOPChunk]) -> str:
    """Build a clean, inline-cited NDMA operational directive from retrieved SOP passages."""
    bullets: list[str] = []
    for item in passages:
        c = item.chunk
        prose = _clean_sop_prose(c.text)
        if not prose:
            continue
        if len(prose) > 280:
            prose = prose[:277].rsplit(" ", 1)[0] + "..."
        bullets.append(f"• {prose} [{c.doc_id}, Page {c.page_number}]")
    return "\n".join(bullets)


async def query_sop_copilot(
    query: str,
    retriever: HybridSOPRetriever,
    top_k: int = 3,
    min_bm25_threshold: float = 0.25,
    settings: Settings | None = None,
) -> SOPCopilotResponse:
    """Retrieve relevant NDMA SOP passages and generate a citation-grounded response."""
    start_ns = time.perf_counter_ns()
    cfg = settings or get_settings()

    retrieved = await run_in_threadpool(retriever.retrieve, query=query, top_k=top_k)
    best_bm25 = max((r.bm25_score for r in retrieved), default=0.0)

    # Anti-hallucination abstention guardrail when query lacks lexical/regulatory grounding
    if not retrieved or best_bm25 < min_bm25_threshold:
        elapsed_ms = round((time.perf_counter_ns() - start_ns) / 1_000_000, 2)
        return SOPCopilotResponse(
            query=query,
            answer=ABSTENTION_MESSAGE,
            abstained=True,
            citations=[],
            model_used="abstention-guardrail",
            latency_ms=elapsed_ms,
            prompt_tokens=0,
            completion_tokens=0,
        )

    citations = [
        SOPCitation(
            chunk_id=r.chunk.chunk_id,
            doc_id=r.chunk.doc_id,
            source_file=r.chunk.source_file,
            page_number=r.chunk.page_number,
            section_title=r.chunk.section_title,
            excerpt=r.chunk.text[:220].strip(),
            rrf_score=r.rrf_score,
            bm25_score=r.bm25_score,
        )
        for r in retrieved
    ]

    context_block = "\n\n".join(
        f"[{r.chunk.doc_id} | Page {r.chunk.page_number} | {r.chunk.section_title}]\n{r.chunk.text}"
        for r in retrieved
    )
    system_prompt = (
        "You are FlareGuard's NDMA Industrial Fire & Hazmat SOP Copilot. Answer strictly using "
        "ONLY the provided SOP context. Cite [Document ID, Page X] after every factual claim. "
        "Never invent evacuation distances, chemicals, or protocols not present in the context."
    )
    user_prompt = f"SOP Context:\n{context_block}\n\nOperator Query: {query}"

    prompt_tokens = len(system_prompt.split()) + len(user_prompt.split())
    completion_tokens = 0
    model_used = "deterministic-grounded-synthesizer"
    answer = ""

    groq_key = cfg.GROQ_API_KEY or cfg.LLM_API_KEY
    model_name = cfg.GROQ_MODEL

    if groq_key and groq_key != "your_groq_api_key_here":
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    GROQ_CHAT_COMPLETIONS_URL,
                    headers={"Authorization": f"Bearer {groq_key}"},
                    json={
                        "model": model_name,
                        "temperature": 0.0,
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                    },
                )
                resp.raise_for_status()
                data = resp.json()
                answer = data["choices"][0]["message"]["content"].strip()
                usage = data.get("usage", {})
                prompt_tokens = int(usage.get("prompt_tokens", prompt_tokens))
                completion_tokens = int(usage.get("completion_tokens", len(answer.split())))
                model_used = model_name
        except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
            logger.warning("Groq LLM synthesis failed, falling back to extractive mode: %s", exc)
            answer = _format_grounded_extractive_answer(query, retrieved)
            completion_tokens = len(answer.split())
    else:
        answer = _format_grounded_extractive_answer(query, retrieved)
        completion_tokens = len(answer.split())

    elapsed_ms = round((time.perf_counter_ns() - start_ns) / 1_000_000, 2)
    return SOPCopilotResponse(
        query=query,
        answer=answer,
        abstained=False,
        citations=citations,
        model_used=model_used,
        latency_ms=elapsed_ms,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
    )

"""
REST API endpoint for FlareGuard's Citation-Grounded NDMA Emergency SOP Copilot.
"""

from dataclasses import asdict

from fastapi import APIRouter, Depends

from app.core.security import verify_access_token
from app.rag import HybridSOPRetriever, get_default_retriever, query_sop_copilot
from app.schemas.rag import SOPCitationResponse, SOPQueryRequest, SOPQueryResponse

router = APIRouter(
    prefix="/api/v1/sop",
    tags=["NDMA SOP Copilot"],
    dependencies=[Depends(verify_access_token)],
)


@router.post("/query", response_model=SOPQueryResponse)
async def query_emergency_sop(
    payload: SOPQueryRequest,
    retriever: HybridSOPRetriever = Depends(get_default_retriever),
) -> SOPQueryResponse:
    """Query indexed NDMA chemical, refinery, thermal, and wildfire emergency SOPs."""
    result = await query_sop_copilot(
        query=payload.query,
        retriever=retriever,
        top_k=payload.top_k,
    )
    return SOPQueryResponse(
        query=result.query,
        answer=result.answer,
        abstained=result.abstained,
        citations=[SOPCitationResponse(**asdict(c)) for c in result.citations],
        model_used=result.model_used,
        latency_ms=result.latency_ms,
        prompt_tokens=result.prompt_tokens,
        completion_tokens=result.completion_tokens,
    )

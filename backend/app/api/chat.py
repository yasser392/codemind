import asyncio
import json
import logging
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.agents.context import (
    Gathered,
    architecture_context,
    explain_context,
    impact_context,
    issues_context,
)
from app.agents.flow import build_flow, final_payload
from app.api.code import _graph
from app.api.dependencies import EmbeddingsDep, GraphsDep, SessionDep, VectorsDep
from app.api.repositories import NOT_FOUND, load_repository
from app.llm.base import ChatMessage
from app.llm.providers import USER_PROVIDERS, build_provider
from app.retrieval.search import HybridSearcher
from app.services.models import ChatTurn, new_id

router = APIRouter(tags=["chat"])
logger = logging.getLogger(__name__)
HISTORY_TURNS = 3


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    conversation_id: Annotated[str | None, Field(max_length=32, pattern=r"^[a-f0-9]+$")] = None


class ValidateResponse(BaseModel):
    ok: bool
    models: list[str]
    message: str


class ProvidersResponse(BaseModel):
    providers: list[str]


def _event(kind: str, data: dict[str, Any]) -> str:
    return f"event: {kind}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@router.get("/providers")
async def providers() -> ProvidersResponse:
    return ProvidersResponse(providers=USER_PROVIDERS)


@router.post("/providers/validate")
async def validate_provider(request: Request) -> ValidateResponse:
    """One minimal call (list models). The key is used for this request only and never echoed."""
    provider = await build_provider(request, need_model=False)
    try:
        result = await provider.validate()
    finally:
        await provider.close()
    return ValidateResponse(ok=result.ok, models=result.models, message=result.message)


@router.post("/repositories/{repository_id}/chat", responses=NOT_FOUND)
async def chat(
    repository_id: str,
    body: ChatRequest,
    request: Request,
    session: SessionDep,
    graphs: GraphsDep,
    vectors: VectorsDep,
    embeddings: EmbeddingsDep,
) -> StreamingResponse:
    """Streams Server-Sent Events: status, token, replace, final or error."""
    graph = await _graph(session, graphs, repository_id)
    repository = await load_repository(session, repository_id)
    provider = await build_provider(request)  # fails with a JSON error before streaming starts
    embedder = await asyncio.to_thread(embeddings.load) if repository.vector_collection else None
    searcher = HybridSearcher(
        session, repository_id, graph, vectors, embedder, repository.vector_collection
    )
    settings = request.app.state.settings

    conversation_id = body.conversation_id or new_id()
    turns = list(
        await session.scalars(
            select(ChatTurn)
            .where(
                ChatTurn.repository_id == repository_id, ChatTurn.conversation_id == conversation_id
            )
            .order_by(ChatTurn.id.desc())
            .limit(HISTORY_TURNS)
        )
    )[::-1]
    history: list[ChatMessage] = []
    for turn in turns:
        history += [
            {"role": "user", "content": turn.question},
            {"role": "assistant", "content": turn.answer},
        ]
    # A follow-up such as "who calls it?" is searched together with what was cited before.
    previous = {c["symbol"] for turn in turns[-1:] for c in turn.citations if c.get("symbol")}
    search_query = " ".join([body.question, *sorted(previous)])

    async def retrieve(intent: str, query: str) -> Gathered:
        budget = settings.context_tokens
        if intent in ("architecture", "docs"):
            return await architecture_context(
                session, repository_id, graph, searcher, query, budget
            )
        if intent == "issues":
            return await issues_context(session, repository_id, budget)
        if intent == "dependencies":
            return await impact_context(session, repository_id, graph, searcher, query, budget)
        return await explain_context(searcher, query, budget)

    flow = build_flow(
        provider, retrieve, f"{repository.owner}/{repository.name}", settings.answer_max_tokens
    )

    async def stream() -> AsyncIterator[str]:
        state: dict[str, Any] = {}
        try:
            async for mode, data in flow.astream(
                {"question": body.question, "search_query": search_query, "history": history},
                stream_mode=["custom", "values"],
            ):
                if mode == "custom":
                    yield _event(data.pop("type"), data)
                else:
                    state = data
            if state.get("error"):
                yield _event("error", state["error"])
                return
            payload = final_payload(state)
            session.add(
                ChatTurn(
                    repository_id=repository_id,
                    conversation_id=conversation_id,
                    question=body.question,
                    answer=payload["answer"],
                    intent=payload["intent"],
                    citations=payload["citations"],
                )
            )
            await session.commit()
            yield _event("final", {"conversation_id": conversation_id, **payload})
        except Exception:
            logger.exception("Chat failed")
            yield _event(
                "error", {"code": "internal_error", "message": "The answer could not be completed."}
            )
        finally:
            await provider.close()

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )

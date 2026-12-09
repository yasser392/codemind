"""Static findings and generated documentation."""

import asyncio
from typing import Any, Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.agents.context import Gathered, architecture_context, issues_context, module_context
from app.agents.flow import build_flow, final_payload
from app.api.code import _graph
from app.api.dependencies import EmbeddingsDep, GraphsDep, SessionDep, VectorsDep
from app.api.repositories import NOT_FOUND, load_repository
from app.errors import AppError
from app.llm.providers import build_provider
from app.retrieval.search import HybridSearcher
from app.services.models import IssueRow, SourceFile

router = APIRouter(tags=["insights"])
SNIPPET_LINES = 2


class IssuesRequest(BaseModel):
    explain: bool = False
    severities: list[Literal["high", "medium", "low"]] | None = None
    limit: int = Field(default=500, ge=1, le=2000)


class Finding(BaseModel):
    id: int
    tool: str
    rule: str
    severity: str
    label: Literal["tool_confirmed", "potential"]
    message: str
    path: str
    line: int
    end_line: int | None
    snippet: str
    snippet_start: int


class Explanation(BaseModel):
    answer: str
    citations: list[dict[str, Any]]
    removed_citations: list[str]
    verified: bool


class IssuesResponse(BaseModel):
    findings: list[Finding]
    summary: dict[str, Any]
    explanation: Explanation | None


class DocumentationRequest(BaseModel):
    target: Literal["readme", "module"] = "readme"
    path: str | None = Field(default=None, max_length=1000)
    language: Literal["en", "fr"] = "en"


class DocumentationResponse(BaseModel):
    markdown: str
    citations: list[dict[str, Any]]
    removed_citations: list[str]
    verified: bool


async def _run_flow(
    request, provider, retrieve, repository, intent: str, language: str, question: str
):
    settings = request.app.state.settings
    flow = build_flow(
        provider,
        retrieve,
        f"{repository.owner}/{repository.name}",
        settings.answer_max_tokens * 2 if intent == "docs" else settings.answer_max_tokens,
        intent=intent,
        language=language,
    )
    try:
        state = await flow.ainvoke({"question": question, "history": []})
    finally:
        await provider.close()
    if state.get("error"):
        error = state["error"]
        raise AppError(error["code"], error["message"], 502)
    return final_payload(state)


@router.post("/repositories/{repository_id}/issues", responses=NOT_FOUND)
async def issues(
    repository_id: str,
    body: IssuesRequest,
    request: Request,
    session: SessionDep,
    graphs: GraphsDep,
) -> IssuesResponse:
    """Findings from ruff, bandit and CodeMind's checks, stored at analysis time. With
    `explain`, the configured model explains the most severe ones."""
    await _graph(session, graphs, repository_id)
    repository = await load_repository(session, repository_id)
    provider = await build_provider(request) if body.explain else None
    query = select(IssueRow).where(IssueRow.repository_id == repository_id)
    if body.severities:
        query = query.where(IssueRow.severity.in_(body.severities))
    rows = list(await session.scalars(query.order_by(IssueRow.id).limit(body.limit)))
    contents = dict(
        list(
            await session.execute(
                select(SourceFile.path, SourceFile.content).where(
                    SourceFile.repository_id == repository_id,
                    SourceFile.path.in_({r.path for r in rows}),
                )
            )
        )
    )
    findings = []
    for row in rows:
        lines = contents.get(row.path, "").split("\n")
        start = max(1, row.line - SNIPPET_LINES)
        end = min(len(lines), (row.end_line or row.line) + SNIPPET_LINES)
        findings.append(
            Finding(
                id=row.id,
                tool=row.tool,
                rule=row.rule,
                severity=row.severity,
                label=row.label,  # type: ignore[arg-type]
                message=row.message,
                path=row.path,
                line=row.line,
                end_line=row.end_line,
                snippet="\n".join(lines[start - 1 : end]),
                snippet_start=start,
            )
        )
    explanation = None
    if provider is not None:
        budget = request.app.state.settings.context_tokens

        async def retrieve(intent: str, query: str) -> Gathered:
            return await issues_context(session, repository_id, budget)

        payload = await _run_flow(
            request,
            provider,
            retrieve,
            repository,
            "issues",
            "en",
            "Explain the most important static-analysis findings and how to check them.",
        )
        explanation = Explanation(
            answer=payload["answer"],
            citations=payload["citations"],
            removed_citations=payload["removed_citations"],
            verified=payload["verified"],
        )
    summary = (repository.summary or {}).get("issues") or {"total": len(findings), "tools": {}}
    return IssuesResponse(findings=findings, summary=summary, explanation=explanation)


@router.post("/repositories/{repository_id}/documentation", responses=NOT_FOUND)
async def documentation(
    repository_id: str,
    body: DocumentationRequest,
    request: Request,
    session: SessionDep,
    graphs: GraphsDep,
    vectors: VectorsDep,
    embeddings: EmbeddingsDep,
) -> DocumentationResponse:
    """Markdown documentation written by the configured model from the real code, with a
    list of the sources it cites."""
    graph = await _graph(session, graphs, repository_id)
    repository = await load_repository(session, repository_id)
    budget = request.app.state.settings.context_tokens
    if body.target == "module":
        exists = body.path and await session.scalar(
            select(SourceFile.id).where(
                SourceFile.repository_id == repository_id, SourceFile.path == body.path
            )
        )
        if not exists:
            raise AppError(
                "file_not_found", "This file is not part of the analyzed repository.", 404
            )
        question = (
            f"Write documentation for the module {body.path}: its purpose, main functions and "
            "classes, and how it is used."
        )
    else:
        question = (
            "Write a README for this repository: what it does, how it is organized, and how to "
            "use it."
        )
    provider = await build_provider(request)
    embedder = await asyncio.to_thread(embeddings.load) if repository.vector_collection else None
    searcher = HybridSearcher(
        session, repository_id, graph, vectors, embedder, repository.vector_collection
    )

    async def retrieve(intent: str, query: str) -> Gathered:
        if body.target == "module" and body.path:
            return await module_context(session, repository_id, graph, body.path, budget)
        return await architecture_context(
            session,
            repository_id,
            graph,
            searcher,
            "overview usage purpose main components",
            budget,
        )

    payload = await _run_flow(
        request, provider, retrieve, repository, "docs", body.language, question
    )
    markdown = payload["answer"].rstrip()
    if payload["citations"]:
        listing = "\n".join(
            f"- [{c['id']}] `{c['path']}` lines {c['start_line']}–{c['end_line']}"
            for c in payload["citations"]
        )
        commit = (repository.commit_sha or "")[:7]
        markdown += f"\n\n## Sources\n\nLines refer to commit `{commit}`.\n\n{listing}\n"
    return DocumentationResponse(
        markdown=markdown,
        citations=payload["citations"],
        removed_citations=payload["removed_citations"],
        verified=payload["verified"],
    )

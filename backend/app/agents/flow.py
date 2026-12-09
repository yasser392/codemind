"""The answer flow as a small LangGraph: route -> retrieve -> generate -> verify (one retry)."""

from collections.abc import Awaitable, Callable
from typing import Any, TypedDict

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph

from app.agents.citations import Source, render_sources, verify_citations
from app.agents.context import Gathered
from app.agents.prompts import CLOSEST, NO_EVIDENCE, RETRY, system_prompt
from app.agents.router import detect_language, route
from app.llm.base import ChatMessage, LLMProvider, ProviderError

MAX_ATTEMPTS = 2


class AnswerState(TypedDict, total=False):
    question: str
    search_query: str
    language: str
    intent: str
    history: list[ChatMessage]
    evidence: bool
    sources: list[Source]
    closest_files: list[str]
    repository_map: str | None
    map_title: str
    draft: str
    answer: str
    citations: list[Source]
    removed: list[str]
    verified: bool
    attempts: int
    error: dict[str, str] | None


Retriever = Callable[[str, str], Awaitable[Gathered]]  # (intent, query) -> sources


def build_flow(
    provider: LLMProvider,
    retrieve: Retriever,
    repository: str,
    max_tokens: int,
    intent: str | None = None,
    language: str | None = None,
):
    """`intent` and `language` skip routing and detection, for the issues and docs endpoints."""

    async def route_node(state: AnswerState) -> AnswerState:
        chosen = intent or route(state["question"])
        get_stream_writer()({"type": "status", "stage": "retrieving", "intent": chosen})
        detected = language or detect_language(state["question"])
        return {"intent": chosen, "language": detected, "attempts": 0}

    async def retrieve_node(state: AnswerState) -> AnswerState:
        gathered = await retrieve(state["intent"], state.get("search_query") or state["question"])
        if not gathered.evidence:
            language = state["language"]
            answer = (gathered.empty_answer or NO_EVIDENCE)[language]
            if gathered.closest_files and not gathered.empty_answer:
                answer += f" {CLOSEST[language]} " + ", ".join(
                    f"`{p}`" for p in gathered.closest_files
                )
            return {
                "evidence": False,
                "answer": answer,
                "closest_files": gathered.closest_files,
                "citations": [],
                "removed": [],
                "verified": False,
            }
        return {
            "evidence": True,
            "sources": gathered.sources,
            "closest_files": gathered.closest_files,
            "repository_map": gathered.repository_map,
            "map_title": gathered.map_title,
        }

    async def generate_node(state: AnswerState) -> AnswerState:
        write = get_stream_writer()
        attempt = state.get("attempts", 0) + 1
        if attempt > 1:
            write({"type": "replace"})
        parts = [f"Question: {state['question']}"]
        if state.get("repository_map"):
            parts.append(f"{state.get('map_title', 'Notes')}:\n{state['repository_map']}")
        parts.append(f"Sources:\n{render_sources(state['sources'])}")
        messages: list[ChatMessage] = [
            *state.get("history", []),
            {"role": "user", "content": "\n\n".join(parts)},
        ]
        if attempt > 1:
            messages += [
                {"role": "assistant", "content": state.get("draft", "") or "(empty)"},
                {"role": "user", "content": RETRY},
            ]
        write({"type": "status", "stage": "answering"})
        draft = ""
        try:
            async for text in provider.chat(
                messages,
                system=system_prompt(repository, state["language"], state["intent"]),
                max_tokens=max_tokens,
            ):
                draft += text
                write({"type": "token", "text": text})
        except ProviderError as error:
            return {"attempts": attempt, "error": {"code": error.code, "message": error.message}}
        return {"attempts": attempt, "draft": draft, "error": None}

    async def verify_node(state: AnswerState) -> AnswerState:
        check = verify_citations(state.get("draft", ""), state["sources"])
        return {
            "answer": check.answer,
            "citations": check.citations,
            "removed": check.removed,
            "verified": check.verified,
        }

    def after_retrieve(state: AnswerState) -> str:
        return "generate" if state.get("evidence") else END

    def after_generate(state: AnswerState) -> str:
        return END if state.get("error") else "verify"

    def after_verify(state: AnswerState) -> str:
        return "generate" if not state["verified"] and state["attempts"] < MAX_ATTEMPTS else END

    graph = StateGraph(AnswerState)
    graph.add_node("route", route_node)
    graph.add_node("retrieve", retrieve_node)
    graph.add_node("generate", generate_node)
    graph.add_node("verify", verify_node)
    graph.add_edge(START, "route")
    graph.add_edge("route", "retrieve")
    graph.add_conditional_edges("retrieve", after_retrieve, ["generate", END])
    graph.add_conditional_edges("generate", after_generate, ["verify", END])
    graph.add_conditional_edges("verify", after_verify, ["generate", END])
    return graph.compile()


def final_payload(state: dict[str, Any]) -> dict[str, Any]:
    return {
        "intent": state.get("intent"),
        "language": state.get("language"),
        "answer": state.get("answer", ""),
        "citations": [
            {
                "id": c.id,
                "path": c.path,
                "start_line": c.start_line,
                "end_line": c.end_line,
                "symbol": c.symbol,
            }
            for c in state.get("citations", [])
        ],
        "removed_citations": state.get("removed", []),
        "verified": state.get("verified", False),
        "evidence": state.get("evidence", False),
        "closest_files": state.get("closest_files", []),
    }

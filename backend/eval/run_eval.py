"""Retrieval evaluation on pinned public repositories. Needs internet access.

Run with `make eval`. Writes eval/results.md. Nothing here is used by the app.
"""

import asyncio
import json
import re
import statistics
import sys
from pathlib import Path

from httpx import ASGITransport, AsyncClient

HERE = Path(__file__).parent
TARGETS = {
    "answerable_hit10": 0.85,
    "identifier_top1": 1.0,
    "negatives_refused": 0.8,
    "wrong_refusals": 0.05,
}


def rank_of(results: list[dict], targets: list[str]) -> int | None:
    for index, result in enumerate(results):
        symbol = re.sub(r"#\d+$", "", result["symbol"] or "")  # "#2": repeated definition
        if symbol in targets:
            return index
    return None


async def analyze(client: AsyncClient, url: str, commit: str) -> str:
    response = await client.post("/api/repositories/analyze", json={"url": url, "ref": commit})
    response.raise_for_status()
    started = response.json()
    while True:
        job = (await client.get(f"/api/jobs/{started['job_id']}")).json()
        if job["stage"] == "done":
            return started["repository_id"]
        if job["stage"] == "failed":
            raise SystemExit(f"Analysis of {url} failed: {job['error']}")
        await asyncio.sleep(0.5)


async def ask(client: AsyncClient, repo: str, question: str) -> dict:
    response = await client.get(
        f"/api/repositories/{repo}/search", params={"q": question, "limit": 10}
    )
    response.raise_for_status()
    return response.json()


async def main() -> None:
    # Imported here: parser processes re-import this module, and should start quickly.
    from app.config import REPO_ROOT, Settings
    from app.main import create_app

    settings = Settings(
        _env_file=None,
        data_dir=HERE / ".data",
        model_cache_dir=REPO_ROOT / "data" / "models",
    )
    app = create_app(settings)
    question_set = sys.argv[1] if len(sys.argv) > 1 else "questions"
    spec = json.loads((HERE / f"{question_set}.json").read_text())
    rows: list[dict] = []
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client,
    ):
        for repo in spec["repositories"]:
            repo_id = await analyze(client, repo["url"], repo["commit"])
            name = repo["url"].removeprefix("https://github.com/")
            for item in repo["intents"]:
                for language in ("en", "fr"):
                    data = await ask(client, repo_id, item[language])
                    rows.append(
                        {
                            "repo": name,
                            "kind": "intent",
                            "language": language,
                            "q": item[language],
                            "rank": rank_of(data["results"], item["targets"]),
                            **_signals(data),
                        }
                    )
            for item in repo["identifiers"]:
                data = await ask(client, repo_id, item["q"])
                rows.append(
                    {
                        "repo": name,
                        "kind": "identifier",
                        "language": "-",
                        "q": item["q"],
                        "rank": rank_of(data["results"], item["targets"]),
                        **_signals(data),
                    }
                )
            for question in repo["negatives"]:
                data = await ask(client, repo_id, question)
                rows.append(
                    {
                        "repo": name,
                        "kind": "negative",
                        "language": "-",
                        "q": question,
                        "rank": None,
                        **_signals(data),
                    }
                )
    report = _report(rows, question_set)
    (HERE / f"{question_set}-results.md").write_text(report)
    print(report)


def _signals(data: dict) -> dict:
    return {
        "evidence": data["evidence"],
        "reason": data["reason"],
        "cosine": data["signals"]["top_cosine"],
        "coverage": data["signals"]["keyword_coverage"],
    }


def _ratio(values: list[bool]) -> float:
    return sum(values) / len(values) if values else 0.0


def _report(rows: list[dict], name: str) -> str:
    intents = [r for r in rows if r["kind"] == "intent"]
    identifiers = [r for r in rows if r["kind"] == "identifier"]
    negatives = [r for r in rows if r["kind"] == "negative"]
    answerable = intents + identifiers
    metrics = {
        "hit@10, English": _ratio(
            [r["rank"] is not None for r in intents if r["language"] == "en"]
        ),
        "hit@10, French": _ratio([r["rank"] is not None for r in intents if r["language"] == "fr"]),
        "MRR, English": statistics.fmean(
            [
                1 / (r["rank"] + 1) if r["rank"] is not None else 0
                for r in intents
                if r["language"] == "en"
            ]
        ),
        "MRR, French": statistics.fmean(
            [
                1 / (r["rank"] + 1) if r["rank"] is not None else 0
                for r in intents
                if r["language"] == "fr"
            ]
        ),
        "identifier ranked first": _ratio([r["rank"] == 0 for r in identifiers]),
        "unanswerable refused": _ratio([not r["evidence"] for r in negatives]),
        "answerable wrongly refused": _ratio([not r["evidence"] for r in answerable]),
    }
    checks = {
        "hit@10, English": metrics["hit@10, English"] >= TARGETS["answerable_hit10"],
        "hit@10, French": metrics["hit@10, French"] >= TARGETS["answerable_hit10"],
        "identifier ranked first": metrics["identifier ranked first"] >= TARGETS["identifier_top1"],
        "unanswerable refused": metrics["unanswerable refused"] >= TARGETS["negatives_refused"],
        "answerable wrongly refused": metrics["answerable wrongly refused"]
        <= TARGETS["wrong_refusals"],
    }
    lines = [
        "# Retrieval evaluation",
        "",
        "Generated by `make eval`. Do not edit by hand.",
        "",
        "| Metric | Value | Target | Pass |",
        "|---|---|---|---|",
    ]
    targets = {
        "hit@10, English": ">= 0.85",
        "hit@10, French": ">= 0.85",
        "identifier ranked first": "1.00",
        "unanswerable refused": ">= 0.80",
        "answerable wrongly refused": "<= 0.05",
    }
    for name, value in metrics.items():
        passed = checks.get(name)
        lines.append(
            f"| {name} | {value:.2f} | {targets.get(name, '-')} | {'-' if passed is None else ('yes' if passed else 'no')} |"
        )
    lines += [
        "",
        "## Questions",
        "",
        "| Repository | Kind | Lang | Question | Rank | Evidence | Reason | Cosine | Coverage |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        rank = "-" if r["rank"] is None else str(r["rank"] + 1)
        cosine = "-" if r["cosine"] is None else f"{r['cosine']:.3f}"
        lines.append(
            f"| {r['repo']} | {r['kind']} | {r['language']} | {r['q']} | {rank} | {r['evidence']} | {r['reason']} | {cosine} | {r['coverage']:.2f} |"
        )
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

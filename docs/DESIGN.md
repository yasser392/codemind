# CodeMind AI: design

This document explains how CodeMind is built and why: the main choices, their trade-offs, and the risks they answer.

## 1. Scope

| Question | Answer | Effect |
|---|---|---|
| Where does it run? | Locally, self-hosted | Localhost only, one backend process, SQLite and embedded Qdrant |
| Question languages | English and French, English interface | Multilingual embeddings, EN/FR routing rules, answers in the question's language |
| Main LLM | Free-tier cloud (Gemini or Groq) | Normally one LLM call per question, rule-based routing, about 6k tokens of context |

## 2. Choices and trade-offs

| # | Usual approach | CodeMind | Reason |
|---|---|---|---|
| 1 | Python 3.11+ | **Python 3.12+** | NetworkX 3.7 requires 3.12 |
| 2 | `bge-small-en-v1.5` | **`minishlab/potion-multilingual-128M`** | French support, and bge is too slow on this laptop (section 5.2) |
| 3 | 12k-token context | **6k default**, configurable | Free-tier rate limits |
| 4 | LLM router | **EN/FR rules**; LLM routing is an option, off by default | Saves one call per question |
| 5 | Delete sources after the job, but also serve file content | **Store the text of indexed files in SQLite**, then delete the temp folder | The code panel, issues and docs all need the source |
| 6 | Run static tools on `POST /issues` | **Run them during analysis**; the endpoint returns stored findings | The files are gone by the time of the request |
| 7 | Reject on GitHub's `size` field at the archive limit | **Separate `MAX_REPO_MB=500` pre-check**; `MAX_ARCHIVE_MB=50` applies to downloaded bytes | `size` describes the repository, not the archive, so small projects with a long history would be refused |
| 8 | Change `DATABASE_URL` only to move to PostgreSQL | True for tables, **not for keyword search** | FTS5 exists only in SQLite. It sits behind a `KeywordIndex` interface |
| 9 | "Score below threshold" means no evidence | **Use raw signals**, not the fused score | Fused scores depend on rank, so even an irrelevant top result scores well |
| 10 | Progress stages | Add **`preparing_model`** and **`checking`** | The first-run model download and the static checks are real waiting time |
| 11 | Basic download limits | Add **`MAX_EXTRACTED_MB=300`** and **`MAX_CHUNKS=20000`** per repository | Decompression bombs; embedded Qdrant warns above 20,000 points |

## 3. Architecture

```mermaid
flowchart LR
  B[Browser: Next.js UI<br/>holds the LLM key] -->|REST and SSE| A[FastAPI on 127.0.0.1]
  A --> J[Job runner, max 2]
  J --> I[Fetch, extract, filter]
  I --> P[Parser worker processes]
  P --> G[Graph JSON]
  I --> C[ruff, bandit, JS checks]
  P --> X[Chunks: SQLite FTS5 + Qdrant]
  A --> R[Hybrid retrieval]
  G --> R
  X --> R
  R --> L[LangGraph agents] -->|key used for this request only| M[LLM provider]
```

- The browser calls FastAPI directly. LLM keys never pass through the Next.js server.
- One Uvicorn process, because embedded Qdrant locks its folder.
- Async SQLAlchemy with `aiosqlite` in WAL mode. Parsing, embedding and Qdrant calls run outside the event loop.
- No migration tool in the MVP. Repository data can be rebuilt by analyzing again.

```
backend/app/{api,services,ingestion,parsing,graph,retrieval,agents,llm}/
backend/tests/fixtures/sample_repo/
backend/eval/          retrieval questions and runner
frontend/app/          /, /repo/[id], /settings
frontend/{components,lib}/
```

## 4. Analysis pipeline

`queued → fetching → extracting → parsing → building_graph → checking → preparing_model → embedding → done | failed`

1. **Validate.** Strict GitHub URL pattern. Everything after `/tree/` is treated as the ref, since branch names can contain slashes.
2. **Resolve.** The GitHub API confirms the repo is public and turns the ref into a commit SHA. Every citation belongs to that SHA. Analyzing the same SHA again returns the existing result.
3. **Fetch and extract.** As in prompt 5.2, plus the extracted-size limit.
4. **Parse.** In separate processes that can be killed. A thread cannot be stopped after 5 seconds, and hostile source can crash Python's `ast`.
5. **Resolve JS/TS imports.** Relative paths, index files and simple `tsconfig` `paths` aliases. Unresolved calls are counted and shown, never guessed.
6. **Check.** Only indexed source files are copied to a clean folder, so a repository cannot supply its own ruff or bandit configuration. ruff also runs with `--isolated`.
7. **Publish.** New data replaces the old only once the job succeeds. Jobs interrupted by a restart are marked failed at startup.

If a repository exceeds `MAX_CHUNKS`, files with the highest graph centrality are indexed first. The Overview tab states how many chunks were left out.

## 5. Retrieval

### 5.1 Chunks

- One chunk per function or method, starting with its path, qualified name and docstring.
- One per class, holding the signature, docstring and method list, so method bodies are not duplicated.
- File-level chunks for module code, and heading-based chunks for README and docs.
- Functions over about 60 lines are split with a 10-line overlap. Both numbers are starting values to check in M4.
- IDs are derived from repo, SHA, path and line range, so re-indexing is idempotent.

### 5.2 Embedding model

Measured on this laptop (i5-1145G7, no NVIDIA GPU detected): 440 functions from the `httpx` package, 10 questions written in both languages. Batches were sorted by length and text was cut at 1,500 characters. Scores are for vector plus keyword search.

| Model | Chunks/s | EN hit@10 | FR hit@10 | Chunks in 500 s |
|---|---|---|---|---|
| `bge-small-en-v1.5` | 9 | 10/10 | 8/10 | 4,500 |
| `paraphrase-multilingual-MiniLM-L12-v2` | 20 | 10/10 | 7/10 | 10,000 |
| **`potion-multilingual-128M`** | 3,142 | 9/10 | 10/10 | over 1 million |

Speed decides this. `httpx` has about 19 functions per file, so a 3,000-file repository could produce over 50,000 chunks. Only potion reaches the 20,000-chunk cap within the 10-minute job limit.

This is a smoke test, not a quality benchmark: 10 questions on one Python repo cannot rank models reliably. The known trade-off is that potion ranked English results lower than bge did. M4 runs a larger evaluation before the choice is final.

The model is about 0.5 GB, downloaded once from Hugging Face. If that fails, analysis still completes with keyword and graph search, and the interface says so.

### 5.3 Vector store

| Option | For | Against |
|---|---|---|
| **Embedded Qdrant (chosen)** | No extra service, same API as the server | One process, exact scan, meant for small collections |
| Qdrant server | Larger collections, several processes | Needs Docker running. Available through `QDRANT_URL` |

Each repository has its own collection, named with the embedding model version. Changing model therefore requires re-indexing instead of mixing vectors.

### 5.4 Query flow

1. **Find identifiers** in the question and match them to graph symbols: exact first, then fuzzy.
2. **Search** vectors (top 20) and keywords (top 20) independently across the whole repository. Keyword search splits `camelCase` and `snake_case` and ignores EN/FR stop words.
3. **Expand** matched symbols by one hop in the graph.
4. **Fuse** with Reciprocal Rank Fusion. Exact symbol matches always rank first.
5. **Pack** to the token budget, merging overlapping line ranges.

**No evidence** means no exact symbol match, *and* top cosine similarity below a calibrated value, *and* weak keyword coverage. The answer is then the fixed message plus the closest files, with no LLM call. Follow-up questions also use the symbols cited in the previous answer.

### 5.5 Evaluation (M4)

`make eval` runs on one Python and one TypeScript repository at pinned commits, with about 50 questions: 15 intents in both languages, 10 identifier lookups, and 10 the repository cannot answer.

| Check | Target |
|---|---|
| Unambiguous identifier ranked first | 100% |
| hit@10, English and French separately | at least 85% |
| Unanswerable questions refused | at least 80% |
| Answerable questions wrongly refused | at most 5% |

If English misses its target, tune the fusion weights first, then try MiniLM with a lower chunk cap. Results are recorded in `backend/eval/` even when they miss.

Tests use a deterministic `FakeEmbedder`, so `make test` needs no network or model.

## 6. Chat and agents

`route → retrieve → specialist → verify → end`, with at most one retry.

- **Streaming and verification conflict**, because citations can only be checked once the text is complete. Text streams as a draft, then a `final` event delivers the answer with verified citations and invented ones removed.
- **Retry** happens only if the answer is empty or has no valid citation. The interface shows that the draft is being replaced.
- **What verification proves:** that the cited lines exist and were given to the model. It does not prove that the model read them correctly, and the README will say so.
- **Rate limits (429):** show the provider's wait time when given. No automatic retries that use up quota.
- **Docs:** one call for a README or for one chosen module, not one call per file.
- **SSE events:** `status`, `token`, `replace`, `final`, `error`.

## 7. Security

There are no user accounts, so the localhost boundary matters most.

| Threat | Control |
|---|---|
| Another website calling the local API | Bind to 127.0.0.1 (Docker ports too), check `Host` and `Origin`, accept only JSON bodies, strict CORS |
| SSRF through a custom provider URL | Resolve once and connect to that checked IP, no redirects, ignore proxy variables. Link-local and metadata addresses are always blocked. Loopback and private addresses, and plain HTTP to them, need `ALLOW_LOCAL_PROVIDERS` |
| SSRF through GitHub | Fixed hosts. Redirects are followed only within `api.github.com`, for renamed repositories |
| Hostile archive | Prompt 5.2 and 5.3, plus the extracted-size limit |
| Hostile source code | Never executed. Killable parser processes, static tools without repository configuration, argument lists only |
| Prompt injection | Tagged sources with delimiters escaped, citation checks, and agents that have no write or network tools |
| Data leaking through rendered markdown | No raw HTML and no images. External links show their destination |
| Key theft | Browser memory by default, log redaction, a content security policy, and no keys in URLs or error messages |

Settings will note that questions and code excerpts go to the chosen provider, and that free tiers may use them to improve their products.

## 8. Interface

**Idea:** CodeMind's promise is evidence, so the line range is the main visual element. Highlighter yellow is reserved for cited code. It marks a citation in an answer and the matching lines in the source panel, and nothing else.

```
+-----------------------------------------------------------+
| pallets/itsdangerous at 3f1c2ab                  Settings |
| Overview  Chat  Graph  Dependencies  Issues  Docs         |
+-----------------------------+-----------------------------+
| How are tokens signed?      | src/itsdangerous/signer.py  |
|                             |  208   def sign(self, value)|
| The value is joined with    | #209     value = want_bytes |
| its signature. [signer.py   | #210     return value + sep |
| 209-210]                    |  211                        |
| Ask about this repository   |                             |
+-----------------------------+-----------------------------+
```

| Token | Dark (default) | Light |
|---|---|---|
| Background | `#1B2430` | `#F5F7FA` |
| Surface | `#253243` | `#FFFFFF` |
| Text | `#E6EBF2` | `#1B2430` |
| Muted text | `#A3B1C2` | `#526173` |
| Evidence | `#F2C94C` | `#FFE27A` behind dark text |
| Interactive | `#8AB8F0` | `#1F5FA8` |

- **Type:** Schibsted Grotesk for the interface and JetBrains Mono for code only, both bundled locally.
- **Layout:** left-aligned, split panes, few cards. Corner radius is 4px on controls and 0 on panes.
- **Home:** the URL field and the list of analyzed repositories come first, with no marketing hero.
- **Graph:** `dagre` left-to-right layout, 300-node cap with the hidden count shown. Node types differ by shape as well as color.
- **Rendering:** the page shell uses Server Components. Workspace tabs are client components because they poll, stream and hold the key.
- Contrast and keyboard use are checked in M5 and M8.

## 9. Versions and tooling

Looked up on 2026-12-09. Exact versions are locked in M1.

| Area | Choice |
|---|---|
| Backend | FastAPI 0.166, Pydantic 2.14, SQLAlchemy 2.1, LangGraph 1.3, NetworkX 3.7, qdrant-client 1.20, fastembed 0.9 |
| Parsers | tree-sitter 0.27 with the JavaScript 0.25 and TypeScript 0.23 grammars (tested together) |
| Frontend | Next.js 16.5, React 19.3, Tailwind 4.3, `@xyflow/react` 13 |
| TypeScript | Newest release below 6.1, because `typescript-eslint` does not accept 7 yet |
| ESLint | 9.39, unless M1 shows that `eslint-config-next` works with 10 |
| Vitest | 4.1, because version 5 needs Node 22 and this machine has Node 20.20 |
| Node | 22 in CI and Docker, with local support for 20.20 |
| Python packages | `uv`, installed by the Makefile into a project folder without sudo |

## 10. Milestones and risks

The work is split into eight milestones, M1 to M8, each with its own acceptance checks. In particular:

- **M2** tests cover the localhost protections.
- **M4** must include evaluation results.
- **M6** needs a Gemini or Groq key in a local environment variable for the live test. Without one, live calls are listed as untested.
- **M8** needs Docker running.

| Risk | Response |
|---|---|
| Potion's English ranking is too weak | The M4 targets and fallback in section 5.5 |
| Call graphs are incomplete for dynamic code | Show resolved and unresolved counts, and label calls as best effort |
| GitHub allows only 60 anonymous API requests an hour | Two requests per analysis, optional `GITHUB_TOKEN`, clear error message |
| Limited disk space on a laptop | Show the space used per repository |

# CodeMind AI

CodeMind analyzes a public GitHub repository on your computer. It maps the code's files, classes, functions and dependencies, and answers questions about the code. Every answer points to the exact lines it is based on.

It runs locally. Chat uses your own API key (Claude, Gemini, Groq, OpenAI, Ollama or any OpenAI-compatible service). Everything else works without a key.

![Overview of an analyzed repository](docs/screenshots/overview.png)

## Features

All of these are implemented. Chat, explanations and documentation are tested with a fake provider and a local stand-in, not yet with a live model (see [Limitations](#limitations)). Planned work is listed under [Roadmap](#roadmap).

- **Analysis of public GitHub repositories.** You see the real stages as they run: download, unpack, parse, build the graph, run checks, index for search.
- **Python, JavaScript and TypeScript parsing.** Files, classes, functions, methods, imports, calls and inheritance, with line ranges.
- **Code graph.** File-level by default; any file expands into its symbols. Filter by folder, search, and see details for any node.
- **Dependency explorer.** For any file or symbol: what it imports, what imports it, what it calls, what calls it, and related files, each linked to the line.
- **Hybrid search.** Named symbols, local embeddings, keywords and graph neighbors. Works without a key.
- **Chat with citations.** Answers cite sources as `[S1]`. Citations that do not match a source given to the model are removed. When nothing relevant is found, CodeMind says so instead of calling the model.
- **Static checks.** ruff and bandit for Python, plus CodeMind's checks for JavaScript and TypeScript and for secret-like values. Each finding is labelled "Tool-confirmed" or "Potential". The model can explain the most severe ones.
- **Documentation generator.** A README or a module page written by your model from the analyzed code, with a list of the sources it cites.
- **Interface.** Dark and light themes; works on tablet-sized screens and up.

| Graph | Dependencies |
|---|---|
| ![File graph of pallets/click](docs/screenshots/graph.png) | ![Dependencies of click's echo function](docs/screenshots/dependencies.png) |
| **Search without a key** | **Static findings** |
| ![Search results](docs/screenshots/search.png) | ![Issues table](docs/screenshots/issues.png) |

These are real screenshots of `pallets/click` analyzed by this version. There is no chat screenshot because no live model was available while building it (see [Limitations](#limitations)).

## Architecture

```mermaid
flowchart LR
  B[Browser: Next.js UI<br/>holds your API key] -->|REST and SSE| A[FastAPI on 127.0.0.1:8000]
  A --> J[Background jobs, 2 at once]
  J --> G1[GitHub API and archive download]
  J --> X[Safe extraction and filters]
  X --> P[Parser processes:<br/>ast, tree-sitter]
  P --> GR[NetworkX graph<br/>saved as JSON]
  X --> C[ruff, bandit, JS checks]
  P --> CH[Chunks]
  CH --> KW[SQLite FTS5]
  CH --> V[Embedded Qdrant<br/>fastembed vectors]
  A --> R[Hybrid retrieval]
  GR --> R
  KW --> R
  V --> R
  R --> AG[LangGraph: route, retrieve,<br/>generate, verify]
  AG -->|your key, this request only| M[LLM provider]
```

Analyzed repositories are never executed, imported, installed or built. Only the text of their files is read.

## Tech stack

Versions from the lock files.

| Part | Versions |
|---|---|
| Backend | Python 3.12+ (tested on 3.13.9), FastAPI 0.166.0, Pydantic 2.14.4, SQLAlchemy 2.1.10 with aiosqlite 0.22.1, Uvicorn 0.56.0 |
| Analysis | tree-sitter 0.27.0 (JavaScript 0.25.0, TypeScript 0.23.2), NetworkX 3.7, ruff 0.17.6, bandit 1.9.4 |
| Search | fastembed 0.9.1 with `minishlab/potion-multilingual-128M`, qdrant-client 1.20.0 (embedded), SQLite FTS5 |
| Agents and models | LangGraph 1.3.0, anthropic 2.18.0, openai 3.66.0 |
| Frontend | Next.js 16.5.1, React 19.3.1, TypeScript 6.0.3, Tailwind CSS 4.3.5, shadcn/ui (radix-ui 1.8.4), `@xyflow/react` 13.0.3, `@dagrejs/dagre` 3.1.4, react-markdown 10.1.0 |
| Tests | pytest 9.2.0, Vitest 4.1.12, Playwright 1.65.2 |

## Quick start

### Local

Requirements: Python 3.12 or later, Node.js 20.19 or later, `make`. No sudo is needed; `uv` is installed into `.tools/`.

```bash
make setup
```

```bash
make dev
```

Open http://localhost:3000. The first analysis downloads the search model (about 0.5 GB) into `data/models`.

### Docker

```bash
docker compose up --build
```

To use a Qdrant server instead of the embedded store, set `QDRANT_URL=http://qdrant:6333` and run `docker compose --profile qdrant up --build`. If ports 3000 or 8000 are taken, run `API_PORT=8010 WEB_PORT=3010 docker compose up --build`.

### Tests and checks

```bash
make test
```

```bash
make lint
```

```bash
cd frontend && npm run e2e
```

```bash
make eval
```

`make eval` downloads two pinned public repositories and needs internet access.

## Configuration

Set these in `.env` (see `.env.example`) or in the environment.

| Variable | Default | Meaning |
|---|---|---|
| `DATA_DIR` | `./data` | Database, graphs, vectors and the search model |
| `GITHUB_TOKEN` | not set | Raises GitHub's limit from 60 to 5,000 requests per hour |
| `FRONTEND_ORIGINS` | `http://localhost:3000,http://127.0.0.1:3000` | Pages allowed to call the API |
| `ALLOWED_HOSTS` | `localhost,127.0.0.1` | Host names the API answers to |
| `ALLOW_LOCAL_PROVIDERS` | `true` | Lets a provider URL point to this computer or local network (for Ollama) |
| `MAX_REPO_MB` | `500` | Largest repository accepted, as reported by GitHub |
| `MAX_ARCHIVE_MB` | `50` | Largest download |
| `MAX_EXTRACTED_MB` | `300` | Largest unpacked size |
| `MAX_FILES` | `3000` | Most files kept from one repository |
| `MAX_FILE_KB` | `500` | Larger files are skipped |
| `MAX_CHUNKS` | `20000` | Most search chunks; the most connected files are kept first |
| `JOB_TIMEOUT_S` | `600` | Longest analysis |
| `PARSE_TIMEOUT_PER_FILE_S` | `5` | Longest parse of one file |
| `CHECK_TIMEOUT_S` | `120` | Longest run of ruff or bandit |
| `RUN_STATIC_CHECKS` | `true` | Run ruff, bandit and CodeMind's checks |
| `CONTEXT_TOKENS` | `6000` | Code sent to the model with each question |
| `EMBEDDING_MODEL` | `minishlab/potion-multilingual-128M` | Search model |
| `QDRANT_URL` | not set | A Qdrant server instead of the embedded store |
| `RATE_LIMIT_PER_MINUTE` | `20` | Per client, on analyze, chat, issues, docs and key checks |
| `NEXT_PUBLIC_API_URL` | `http://localhost:8000` | Backend address used by the browser, set at build time |

## Your API key

1. Open **Settings**, choose a provider and paste your key.
2. **Check connection** makes one request that lists the provider's models.
3. **Save settings** keeps the key in memory until you reload the page. Tick **Remember on this device** to store it in the browser's local storage. **Forget key** removes it.

The key goes from your browser to the CodeMind backend with each chat request, and from there to the provider. The backend never stores or logs it. Questions and code excerpts are sent to the provider you chose; free tiers may use them to improve their products. See [SECURITY.md](docs/SECURITY.md).

| Provider | Notes |
|---|---|
| Anthropic | Official SDK. Uses the model you choose from the list. |
| Google Gemini, Groq, OpenAI | Through their OpenAI-compatible APIs. |
| Ollama | Base URL `http://localhost:11434/v1` (in Docker: `http://host.docker.internal:11434/v1`). |
| Other | Any OpenAI-compatible API. The address is checked and the connection is pinned to it. |

## API

Interactive documentation: http://localhost:8000/docs. Errors always have the shape `{"error": {"code", "message", "details"?}}`.

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/repositories/analyze` | Start an analysis: `{url, ref?}` |
| GET | `/api/repositories` | Analyzed repositories |
| GET, DELETE | `/api/repositories/{id}` | Summary, or delete everything stored |
| GET | `/api/jobs/{id}` | Stage and progress |
| GET | `/api/repositories/{id}/files` | Indexed files |
| GET | `/api/repositories/{id}/files/content?path=&start=&end=` | Source lines (indexed files only) |
| GET | `/api/repositories/{id}/graph?level=file\|symbol&focus=&directory=&limit=` | Graph for display |
| GET | `/api/repositories/{id}/dependencies?node=` | Imports, importers, calls, callers, related files |
| GET | `/api/repositories/{id}/nodes?q=` | Find files and symbols by name |
| GET | `/api/repositories/{id}/search?q=` | Hybrid search, no key needed |
| POST | `/api/repositories/{id}/chat` | Streaming answer with citations (needs a provider) |
| POST | `/api/repositories/{id}/issues` | Static findings; `{explain: true}` adds a model explanation |
| POST | `/api/repositories/{id}/documentation` | README or module documentation (needs a provider) |
| GET | `/api/providers` | Supported providers |
| POST | `/api/providers/validate` | Check a provider configuration |
| GET | `/api/health` | Health check |

Provider settings travel in the headers `X-LLM-Provider`, `X-LLM-Key`, `X-LLM-Model` and `X-LLM-Base-URL`.

## Examples

Find where something is, without a key:

```bash
curl "http://localhost:8000/api/repositories/<id>/search?q=How%20are%20options%20parsed%3F"
```

Questions that work well in chat:

- "What does `Signer.derive_key` do?"
- "How is the project organized?"
- "What happens if I change `want_bytes`?"
- "Are there security issues in this code?"
- "Comment la classe `Signer` vérifie-t-elle une signature ?"

## Limitations

- **Live model calls were not tested.** No API key was available while building this version. Chat, explanations and documentation were tested with a deterministic fake provider and with a local stand-in server, and both adapters were tested against recorded-style HTTP responses.
- **French retrieval is weak.** On a held-out evaluation, English questions found the right code within the top 10 results 90% of the time, but French questions only 10%. Most French questions are answered "no evidence" with the closest files. Asking in English, or naming the function, works much better. See `backend/eval/`.
- **Call links are best effort.** Calls through variables (`client.get()`) are not linked, because that needs type inference. The overview shows how many calls were linked.
- **Only Python, JavaScript and TypeScript are parsed.** Other files are still searchable when they are text.
- **Citations prove where an answer comes from, not that it is right.** CodeMind checks that each cited source exists and was given to the model; the explanation can still be wrong.
- **Static checks respect `# noqa` and `# nosec` comments** written by the repository's authors.
- **The content security policy allows inline scripts**, which Next.js needs without per-request nonces. It does restrict where the page can send data.
- **One user, one machine.** There are no accounts. The API listens on 127.0.0.1 and rejects other websites.

## Roadmap

- Translate French questions into English search terms (the main fix for French retrieval).
- Type-aware call linking.
- More languages: Go, Java, Rust.
- Private repositories, user accounts, PostgreSQL, a task queue (Celery or Redis).
- Comparing two repositories or two commits; team features.

## Contributing

See [CONTRIBUTING.md](docs/CONTRIBUTING.md) and [CODE_OF_CONDUCT.md](docs/CODE_OF_CONDUCT.md). Changes are listed in [CHANGELOG.md](docs/CHANGELOG.md). Design notes: [DESIGN.md](docs/DESIGN.md) and [DECISIONS.md](docs/DECISIONS.md).

## License

[MIT](LICENSE)

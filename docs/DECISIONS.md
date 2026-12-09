# Decisions

The main trade-offs are explained in `DESIGN.md`, section 2.

| Milestone | Decision | Reason |
|---|---|---|
| Design | Local self-hosted, EN/FR questions, free-tier LLM first | Project scope: private by default, usable without paying for a model |
| Design | Python 3.12+ | NetworkX 3.7 requires it |
| Design | `potion-multilingual-128M` embeddings, pending the M4 evaluation | Multilingual and fast enough on a laptop CPU |
| M1 | uv 0.13.13 installed in `.tools/` by the Makefile | Not on the machine; needs no sudo |
| M1 | TypeScript 6.0 instead of 7.0 | `eslint-config-next` requires below 6.1 |
| M1 | ESLint 9, although npm marks it unsupported | `eslint-plugin-react`, used by `eslint-config-next`, does not accept 10 |
| M1 | Vitest 4 and happy-dom | Vitest 5 and jsdom 31 need Node 22; this machine has Node 20 |
| M1 | Fonts bundled with Fontsource | No font requests to third parties, and builds work offline |
| M1 | Redaction in the log formatter instead of a log filter | Filters do not see formatted tracebacks |
| M1 | Own middleware for Host, Origin and JSON checks | CORS alone does not stop a request from being processed |
| M2 | A repository entry is one owner/name/ref, with a stable id | Analyzing a new commit replaces the data without breaking links |
| M2 | GitHub is checked in the request, before the job starts | Wrong addresses fail at once with a clear message |
| M2 | Unsafe paths reject the whole archive; links and devices are only skipped | GitHub never produces escaping paths, but symlinks are common |
| M2 | SQLAlchemy async, aiosqlite, httpx | Required storage and downloads |
| M3 | NetworkX, tree-sitter with JS and TS grammars | Required graph and parser libraries |
| M3 | Centrality = distinct callers, importers and subclasses, not PageRank | NetworkX PageRank needs SciPy; this measure is easy to explain |
| M3 | Calls on parameters and local variables are not resolved | Avoids edges to the wrong function with the same name |
| M3 | Decorator lines count as part of a symbol's range | Citations then show the decorators |
| M3 | Schema version in SQLite; an outdated database is rebuilt | No migrations in the MVP, and all data can be rebuilt |
| M3 | Extra `/nodes?q=` endpoint | The dependency explorer needs a searchable picker |
| M4 | fastembed with `potion-multilingual-128M`, embedded Qdrant, one collection per analysis | Measured fastest multilingual option; a new collection lets a failed update keep the old one |
| M4 | Keyword search in SQLite FTS5 without stemming | Stemming made French and unanswerable questions worse in the evaluation |
| M4 | Evidence = named symbol, or strong cosine, or cosine plus rarity-weighted keyword coverage | Fused rank scores cannot tell relevant from irrelevant |
| M4 | Plain words that match a symbol name get no first-place bonus | Words like "delay" or "status" are often unrelated symbols |
| M4 | Test files count half unless the question mentions tests | Tests otherwise crowd out the code being asked about |
| M4 | Small French-English glossary for keyword terms | Code is mostly in English; French questions found no keywords |
| M4 | Thresholds tuned on `eval/questions.json`, checked once on `eval/heldout.json` | Keeps the reported numbers honest about tuning |
| M4 | A failed model load is retried after 10 minutes, not on every request | Avoids repeated 0.5 GB download attempts while offline |
| M5 | shadcn/ui components, with `clsx` + `tailwind-merge` instead of the new `cn` package | The CLI added `cn`; the established helpers are better known |
| M5 | Theme script through `useServerInsertedHTML` | A script in JSX triggers a React warning in development |
| M5 | Symbol graph hides symbols without links and counts them | 41 of 88 symbols in markupsafe had no links and made the view unreadable |
| M5 | Code font without ligatures | Ligatures turned `->` into an arrow, which misrepresents code |
| M6 | Rule-based EN/FR router, no LLM routing call | Free-tier quotas; rules are testable |
| M6 | LangGraph: route, retrieve, generate, verify with at most one retry | Prompt requirement; small and explicit |
| M6 | Chat stores questions, answers and citations, never keys or prompts | Follow-ups need history; keys must not persist |
| M6 | Follow-up questions are searched together with the symbols cited in the last answer | "Who calls it?" has no symbol name |
| M6 | Custom provider URLs: resolved once, checked, connection pinned to the checked IP | Blocks DNS rebinding to internal addresses |
| M6 | No SDK retries (`max_retries=0`) | Automatic retries would spend the user's quota |
| M6 | Markdown answers via react-markdown with raw HTML and images disabled | Prevents markup injection and image-based data leaks |
| M7 | Static checks run during analysis on a copy holding only indexed .py files | Files are deleted after analysis; a repository cannot ship check settings |
| M7 | ruff labels "Tool-confirmed"; bandit "Tool-confirmed" only at high confidence; CodeMind heuristics "Potential" | Matches how reliable each source is |
| M7 | ruff and bandit become runtime dependencies | Needed by the analysis itself |
| M7 | Inline `# noqa` and `# nosec` are respected | They are the authors' documented decisions; flagged in README limitations |
| M7 | Static checks can be turned off (`RUN_STATIC_CHECKS`); tests turn them on only where needed | Halved the test suite's time |
| M8 | In-memory per-client rate limit, 20 per minute on expensive endpoints | One process, local use; no Redis needed |
| M8 | Content security policy keeps `'unsafe-inline'` scripts but restricts `connect-src` | Next.js inlines scripts; the key must only reach the backend |
| M8 | Ports configurable in Compose (`API_PORT`, `WEB_PORT`) | Port 8000 was taken on the build machine |
| M8 | Playwright through Node instead of Python | One toolchain and one browser download for the TypeScript frontend |
| M8 | Smoke test mocks the API in the browser | Runs in CI without the backend, GitHub or a key |
| Post-M8 | Middleware order: LocalBoundary, CORS, Hardening, UnexpectedError, routes | Rate-limit, size-limit and 500 answers had no CORS headers, so the browser hid them and the page said the backend was unreachable |
| Post-M8 | Unhandled exceptions are caught by a middleware inside CORS, not by an `Exception` handler | Starlette sends the handler's 500 from its outermost layer, outside CORS |
| Post-M8 | Provider errors include the provider's own `message`, redacted and cut to 300 characters | "Groq returned an error (status 400)" gave no way to see that the model was wrong. The message can quote the request, hence the limit |
| Post-M8 | Settings no longer pre-selects the first model in the provider's list | Lists are sorted by name; on Groq the first entry may be a speech, safety or small model that fails every request |
| Post-M8 | Context-window refusals get their own error (`context_too_long`) asking for a model with at least 16,000 tokens | Measured: a documentation request is about 14,000 characters of prompt plus 3,000 tokens for the answer, about 7,000 to 8,600 tokens, so 4k and 8k models fail on every request |

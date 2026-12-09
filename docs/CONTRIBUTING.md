# Contributing

Thank you for helping. Please read [DESIGN.md](DESIGN.md) for how the project fits together and [DECISIONS.md](DECISIONS.md) for the choices already made.

## Setup

```bash
make setup
```

```bash
make dev
```

## Before opening a pull request

```bash
make lint
```

```bash
make test
```

```bash
cd frontend && npm run e2e
```

- Backend logic gets a failing test first, then the code. UI code gets tests right after it.
- Tests must not need the network or an API key. Use the fixture repository (`backend/tests/fixtures/sample_repo/`), `FakeEmbedder` and `FakeLLMProvider`. Mark any network test `@pytest.mark.network`.
- Never commit `.env`, keys, downloaded repositories or `data/`.
- Record decisions in `docs/DECISIONS.md` (one line: decision and reason).
- If you change search ranking or the evidence thresholds, run `make eval` and include the before and after numbers. Do not tune on `eval/heldout.json`.

## Areas

- `backend/app/ingestion`: URL checks, GitHub, extraction, filters
- `backend/app/parsing`: language parsers; add a language by registering a `LanguageParser` in `registry.py`
- `backend/app/graph`: graph building and queries
- `backend/app/retrieval`: chunking, embeddings, keyword and vector search
- `backend/app/agents`, `backend/app/llm`: grounded answers and provider adapters
- `backend/app/checks`: static checks
- `frontend/`: Next.js interface

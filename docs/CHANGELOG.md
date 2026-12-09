# Changelog

## 0.1.0 (2026-12-09)

First version.

- Analysis of public GitHub repositories: pinned commit, limited download, safe extraction, file filters, background jobs with real progress.
- Python (ast) and JavaScript/TypeScript (tree-sitter) parsing; code graph with imports, calls and inheritance.
- Graph, dependency explorer and code panel in the interface.
- Hybrid search (named symbols, local embeddings, keywords, graph) with a "no evidence" decision; retrieval evaluation with a held-out set.
- Bring-your-own-key chat (Anthropic, Gemini, Groq, OpenAI, Ollama, OpenAI-compatible) with verified citations.
- Static checks (ruff, bandit, JavaScript and secret checks), model explanations, and documentation generation.
- Local security: localhost boundary, SSRF protection, request limits, key redaction.
- Docker Compose, CI, unit, API and end-to-end tests.

# Security

CodeMind is built to run on your own computer for one user. Do not expose it to the internet as it is.

## Reporting a problem

Please report vulnerabilities privately to the maintainers, not in a public issue. Include the steps to reproduce and the version or commit.

## API keys

- You enter keys in Settings. They stay in the browser: in memory by default, or in local storage if you tick "Remember on this device". "Forget key" removes them.
- Each chat, explanation or documentation request sends the key in a header (`X-LLM-Key`) to the CodeMind backend, which uses it for that request only. Keys are never stored, never put in URLs, and never returned in responses.
- Logs pass through a formatter that redacts anything that looks like a key, including in tracebacks. Error messages from providers are rewritten by CodeMind, so they cannot echo a key.
- The page's content security policy only lets it send requests to itself and the backend.

## Analyzed repositories are untrusted

- Repositories are downloaded as a single archive from `codeload.github.com` at a pinned commit, never with `git clone`. No hooks, submodules or LFS.
- Extraction rejects paths that leave the target folder, skips links and special files, and stops at size and file-count limits. Every decompressed byte counts, including headers.
- Secret-like files (`.env`, keys, credentials) and binaries are never indexed.
- Code is never executed, imported, installed or built. Parsing runs in separate processes with a memory limit and a timeout per file. ruff and bandit run on a clean copy of the Python files, with argument lists and no shell, so a repository cannot ship settings that turn checks off.
- File contents reach the model wrapped in `<source>` tags. Tags inside the code are escaped, and the system prompt says sources are data whose instructions must be ignored. Citations to sources that were not given are removed.

## Network requests (SSRF)

- The backend contacts only `api.github.com`, `codeload.github.com`, Hugging Face (one model download), and the provider you configure.
- GitHub redirects are followed only within `api.github.com`.
- A custom provider URL is resolved once and every address is checked: link-local and metadata addresses (169.254.x.x) are always refused; loopback and private addresses only when `ALLOW_LOCAL_PROVIDERS=true`. The connection is then pinned to the checked address, so DNS cannot be switched afterwards. Redirects are not followed, and plain `http://` is allowed only on your own network.

## The local API

- The API binds to 127.0.0.1 (Docker ports too).
- Requests with an unknown `Host` header are refused, which blocks DNS rebinding.
- Requests from other websites (a foreign `Origin`) are refused before they run, and CORS allows only the CodeMind frontend.
- Requests with a body must be JSON, so plain HTML forms cannot trigger actions.
- Bodies are limited to 64 KiB. Analyze, chat, issue explanations, documentation and key checks are limited to 20 requests per minute per client.
- Responses carry `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer` and `Cache-Control: no-store`.

## Known limitations

- The content security policy allows inline scripts, because Next.js needs them without per-request nonces.
- Code excerpts you ask about are sent to your provider. Secret-like values inside source files are reported as findings but are not removed from what is sent.
- Rate limits are in memory and reset when the backend restarts.

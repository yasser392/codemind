export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export interface Health {
  status: "ok";
  version: string;
}

export type JobStage =
  | "queued"
  | "fetching"
  | "extracting"
  | "parsing"
  | "building_graph"
  | "checking"
  | "preparing_model"
  | "embedding"
  | "done"
  | "failed";

export interface ErrorBody {
  code: string;
  message: string;
  details?: unknown;
}

export interface Job {
  id: string;
  repository_id: string;
  stage: JobStage;
  progress_current: number | null;
  progress_total: number | null;
  error: ErrorBody | null;
}

export interface CentralNode {
  id: string;
  label: string;
  type: string;
  path: string | null;
  score: number;
}

export interface RepositorySummary {
  files: number;
  lines: number;
  languages: Record<string, number>;
  skipped: Record<string, number>;
  symbols: number;
  classes: number;
  functions: number;
  packages: number;
  calls: { resolved: number; external: number; unresolved: number } | null;
  parse_errors: number;
  central: CentralNode[];
  chunks: number;
  chunks_dropped: number;
  vector_search: boolean;
  vector_error: string | null;
}

export interface Repository {
  id: string;
  owner: string;
  name: string;
  ref: string;
  commit_sha: string | null;
  status: "analyzing" | "ready" | "failed";
  latest_job_id: string | null;
  summary: RepositorySummary | null;
  analyzed_at: string | null;
}

export interface FileEntry {
  path: string;
  language: string;
  lines: number;
  symbols: number;
  parse_error: string | null;
}

export interface FileContent {
  path: string;
  language: string;
  start: number;
  end: number;
  total_lines: number;
  content: string;
}

export type NodeType = "File" | "Class" | "Function" | "Method" | "ExternalPackage";

export interface NodeInfo {
  id: string;
  label: string;
  type: NodeType | string;
  path: string | null;
  start_line: number | null;
  end_line: number | null;
  line: number | null;
}

export interface GraphNode {
  id: string;
  label: string;
  type: NodeType | string;
  path: string | null;
  language: string | null;
  start_line: number | null;
  end_line: number | null;
  signature: string | null;
  doc: string | null;
  score: number;
}

export interface GraphEdge {
  source: string;
  target: string;
  type: string;
}

export interface GraphData {
  nodes: GraphNode[];
  edges: GraphEdge[];
  hidden: number;
}

export interface SearchHit {
  chunk_id: string;
  path: string;
  start_line: number;
  end_line: number;
  symbol: string | null;
  symbol_type: string;
  language: string;
  score: number;
  sources: string[];
  content: string;
}

export interface SearchResult {
  query: string;
  evidence: boolean;
  reason: string;
  identifiers: string[];
  results: SearchHit[];
  closest_files: string[];
  vector_search: boolean;
}

export interface Citation {
  id: string;
  path: string;
  start_line: number;
  end_line: number;
  symbol: string | null;
}

export interface ChatFinal {
  conversation_id: string;
  intent: string;
  language: string;
  answer: string;
  citations: Citation[];
  removed_citations: string[];
  verified: boolean;
  evidence: boolean;
  closest_files: string[];
}

export type ChatEvent =
  | { kind: "status"; stage: string }
  | { kind: "token"; text: string }
  | { kind: "replace" }
  | { kind: "final"; data: ChatFinal }
  | { kind: "error"; code: string; message: string };

export interface IssueFinding {
  id: number;
  tool: string;
  rule: string;
  severity: "high" | "medium" | "low";
  label: "tool_confirmed" | "potential";
  message: string;
  path: string;
  line: number;
  end_line: number | null;
  snippet: string;
  snippet_start: number;
}

export interface GeneratedText {
  citations: Citation[];
  removed_citations: string[];
  verified: boolean;
}

export interface IssuesResult {
  findings: IssueFinding[];
  summary: { total?: number; by_severity?: Record<string, number>; tools?: Record<string, string> };
  explanation: (GeneratedText & { answer: string }) | null;
}

export interface Documentation extends GeneratedText {
  markdown: string;
}

export interface Dependencies {
  node: NodeInfo;
  imports: NodeInfo[];
  imported_by: NodeInfo[];
  calls: NodeInfo[];
  called_by: NodeInfo[];
  related: NodeInfo[];
}

export class ApiError extends Error {
  constructor(
    readonly code: string,
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

function isErrorResponse(value: unknown): value is { error: ErrorBody } {
  if (typeof value !== "object" || value === null || !("error" in value)) return false;
  const { error } = value;
  return typeof error === "object" && error !== null && "code" in error && "message" in error;
}

type Query = Record<string, string | number | undefined | null>;

function url(path: string, query?: Query): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query ?? {})) {
    if (value !== undefined && value !== null && value !== "") params.set(key, String(value));
  }
  const search = params.toString();
  return `${API_URL}/api${path}${search ? `?${search}` : ""}`;
}

async function request<T>(path: string, init?: RequestInit & { query?: Query }): Promise<T> {
  let response: Response;
  try {
    response = await fetch(url(path, init?.query), { cache: "no-store", ...init });
  } catch (cause) {
    if (init?.signal?.aborted) throw cause;
    throw new ApiError("unreachable", `The backend is not reachable at ${API_URL}. Start it with make dev.`, 0);
  }
  if (response.status === 204) return undefined as T;
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    if (isErrorResponse(body)) throw new ApiError(body.error.code, body.error.message, response.status);
    throw new ApiError("unknown", `The backend returned status ${response.status}.`, response.status);
  }
  return body as T;
}

const json = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

/** Parses a Server-Sent Events stream into chat events. */
export async function* readEvents(body: ReadableStream<Uint8Array>): AsyncGenerator<ChatEvent> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    buffer += decoder.decode(value, { stream: !done });
    let end: number;
    while ((end = buffer.indexOf("\n\n")) !== -1) {
      const block = buffer.slice(0, end);
      buffer = buffer.slice(end + 2);
      let kind = "";
      let data = "";
      for (const line of block.split("\n")) {
        if (line.startsWith("event: ")) kind = line.slice(7);
        else if (line.startsWith("data: ")) data += line.slice(6);
      }
      const parsed: unknown = data ? JSON.parse(data) : {};
      if (kind === "final") yield { kind, data: parsed as ChatFinal };
      else if (kind === "token") yield { kind, text: (parsed as { text: string }).text };
      else if (kind === "replace") yield { kind };
      else if (kind === "status") yield { kind, stage: (parsed as { stage: string }).stage };
      else if (kind === "error") yield { kind, ...(parsed as { code: string; message: string }) };
    }
    if (done) return;
  }
}

export const api = {
  health: (signal?: AbortSignal) => request<Health>("/health", { signal }),
  analyze: (repoUrl: string, ref?: string) =>
    request<{ repository_id: string; job_id: string }>("/repositories/analyze", json({ url: repoUrl, ref: ref || null })),
  repositories: (signal?: AbortSignal) => request<Repository[]>("/repositories", { signal }),
  repository: (id: string, signal?: AbortSignal) => request<Repository>(`/repositories/${encodeURIComponent(id)}`, { signal }),
  deleteRepository: (id: string) => request<void>(`/repositories/${encodeURIComponent(id)}`, { method: "DELETE" }),
  job: (id: string, signal?: AbortSignal) => request<Job>(`/jobs/${encodeURIComponent(id)}`, { signal }),
  files: (id: string, signal?: AbortSignal) =>
    request<{ files: FileEntry[] }>(`/repositories/${encodeURIComponent(id)}/files`, { signal }),
  fileContent: (id: string, path: string, signal?: AbortSignal) =>
    request<FileContent>(`/repositories/${encodeURIComponent(id)}/files/content`, { signal, query: { path } }),
  graph: (id: string, query: { level: "file" | "symbol"; focus?: string; directory?: string; limit?: number }, signal?: AbortSignal) =>
    request<GraphData>(`/repositories/${encodeURIComponent(id)}/graph`, { signal, query }),
  dependencies: (id: string, node: string, signal?: AbortSignal) =>
    request<Dependencies>(`/repositories/${encodeURIComponent(id)}/dependencies`, { signal, query: { node } }),
  search: (id: string, q: string, signal?: AbortSignal) =>
    request<SearchResult>(`/repositories/${encodeURIComponent(id)}/search`, { signal, query: { q } }),
  validateProvider: (headers: Record<string, string>) =>
    request<{ ok: boolean; models: string[]; message: string }>("/providers/validate", {
      method: "POST",
      headers: { "Content-Type": "application/json", ...headers },
      body: "{}",
    }),
  /** Starts a chat answer. Returns the event stream, or throws ApiError before it starts. */
  async chat(id: string, question: string, conversationId: string | null, headers: Record<string, string>, signal?: AbortSignal) {
    let response: Response;
    try {
      response = await fetch(url(`/repositories/${encodeURIComponent(id)}/chat`), {
        method: "POST",
        headers: { "Content-Type": "application/json", ...headers },
        body: JSON.stringify({ question, conversation_id: conversationId }),
        signal,
        cache: "no-store",
      });
    } catch (cause) {
      if (signal?.aborted) throw cause;
      throw new ApiError("unreachable", `The backend is not reachable at ${API_URL}.`, 0);
    }
    if (!response.ok || !response.body) {
      const body: unknown = await response.json().catch(() => null);
      if (isErrorResponse(body)) throw new ApiError(body.error.code, body.error.message, response.status);
      throw new ApiError("unknown", `The backend returned status ${response.status}.`, response.status);
    }
    return readEvents(response.body);
  },
  issues: (id: string, explain: boolean, headers: Record<string, string> = {}, signal?: AbortSignal) =>
    request<IssuesResult>(`/repositories/${encodeURIComponent(id)}/issues`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...headers },
      body: JSON.stringify({ explain }),
      signal,
    }),
  documentation: (
    id: string,
    body: { target: "readme" | "module"; path?: string; language: "en" | "fr" },
    headers: Record<string, string>,
  ) =>
    request<Documentation>(`/repositories/${encodeURIComponent(id)}/documentation`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...headers },
      body: JSON.stringify(body),
    }),
  searchNodes: (id: string, q: string, signal?: AbortSignal) =>
    request<{ nodes: NodeInfo[] }>(`/repositories/${encodeURIComponent(id)}/nodes`, { signal, query: { q } }),
};

export function githubUrl(repository: Pick<Repository, "owner" | "name">): string {
  return `https://github.com/${repository.owner}/${repository.name}`;
}

export function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : "Something went wrong.";
}

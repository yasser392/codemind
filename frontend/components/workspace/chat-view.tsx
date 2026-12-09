"use client";

import Link from "next/link";
import { useRef, useState } from "react";
import { Empty, ErrorState, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { api, errorMessage, type ChatFinal, type SearchResult } from "@/lib/api";
import { isConfigured, providerHeaders, useProvider } from "@/lib/provider-store";
import { AnswerText } from "./answer-text";
import { useOpenCode } from "./code-panel";

interface Turn {
  question: string;
  draft: string;
  status: string | null;
  final: ChatFinal | null;
  error: string | null;
}

const STATUS: Record<string, string> = {
  retrieving: "Finding the relevant code…",
  answering: "Writing the answer…",
  replace: "The draft cited no sources. Asking again…",
};

export function ChatView({ repositoryId }: { repositoryId: string }) {
  const provider = useProvider();
  const openCode = useOpenCode();
  const [turns, setTurns] = useState<Turn[]>([]);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const conversation = useRef<string | null>(null);
  const controller = useRef<AbortController | null>(null);

  if (!isConfigured(provider)) {
    return (
      <div className="max-w-3xl py-6">
        <div className="border-l-2 border-interactive py-1 pl-4">
          <p className="font-medium">Configure a language model to ask questions.</p>
          <p className="mt-1 text-muted">
            Chat needs your own API key. <Link href="/settings" className="text-interactive underline">Open Settings</Link>{" "}
            to add one. You can search the code below without a key.
          </p>
        </div>
        <CodeSearch repositoryId={repositoryId} />
      </div>
    );
  }

  const update = (index: number, change: (turn: Turn) => Turn) =>
    setTurns((current) => current.map((turn, i) => (i === index ? change(turn) : turn)));

  async function ask(event: React.FormEvent) {
    event.preventDefault();
    const text = question.trim();
    if (!text || busy || !isConfigured(provider)) return;
    const index = turns.length;
    setTurns((current) => [...current, { question: text, draft: "", status: STATUS.retrieving ?? null, final: null, error: null }]);
    setQuestion("");
    setBusy(true);
    controller.current = new AbortController();
    try {
      const events = await api.chat(repositoryId, text, conversation.current, providerHeaders(provider), controller.current.signal);
      for await (const event of events) {
        if (event.kind === "token") update(index, (t) => ({ ...t, draft: t.draft + event.text, status: null }));
        else if (event.kind === "replace") update(index, (t) => ({ ...t, draft: "", status: STATUS.replace ?? null }));
        else if (event.kind === "status") update(index, (t) => ({ ...t, status: STATUS[event.stage] ?? null }));
        else if (event.kind === "error") update(index, (t) => ({ ...t, status: null, error: event.message }));
        else if (event.kind === "final") {
          conversation.current = event.data.conversation_id;
          update(index, (t) => ({ ...t, status: null, final: event.data }));
        }
      }
    } catch (cause) {
      if (!controller.current.signal.aborted) update(index, (t) => ({ ...t, status: null, error: errorMessage(cause) }));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex max-w-3xl flex-col py-6">
      {turns.length === 0 ? (
        <Empty>
          Ask how something works, where it is defined, or how the project is organized. Every
          answer links to the lines it is based on.
        </Empty>
      ) : (
        <ol className="space-y-8" aria-live="polite">
          {turns.map((turn, index) => (
            <li key={index}>
              <p className="font-medium">{turn.question}</p>
              <div className="mt-2">
                {turn.final ? (
                  <FinalAnswer final={turn.final} onCite={(c) => openCode({ path: c.path, start: c.start_line, end: c.end_line, cited: true })} />
                ) : turn.draft ? (
                  <p className="whitespace-pre-wrap text-muted">{turn.draft}</p>
                ) : null}
                {turn.status ? <Loading label={turn.status} /> : null}
                {turn.error ? <ErrorState message={turn.error} /> : null}
              </div>
            </li>
          ))}
        </ol>
      )}
      <form onSubmit={ask} className="sticky bottom-0 mt-8 border-t border-line bg-background py-4">
        <Label htmlFor="question">Question</Label>
        <div className="mt-2 flex gap-2">
          <textarea
            id="question"
            name="question"
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey) {
                event.preventDefault();
                event.currentTarget.form?.requestSubmit();
              }
            }}
            rows={2}
            maxLength={2000}
            placeholder="How are requests retried? / Comment les erreurs sont-elles gérées ?"
            className="min-h-16 flex-1 resize-y rounded-control border border-line bg-surface px-3 py-2 text-foreground"
          />
          <div className="flex flex-col gap-2">
            <Button type="submit" disabled={busy || !question.trim()}>
              Ask
            </Button>
            {busy ? (
              <Button type="button" variant="ghost" onClick={() => controller.current?.abort()}>
                Stop
              </Button>
            ) : null}
          </div>
        </div>
        <p className="mt-2 text-xs text-muted">
          Using {provider.model}. Citations are checked against the code that was sent; the
          explanation itself can still be wrong.
        </p>
      </form>
    </div>
  );
}

function FinalAnswer({ final, onCite }: { final: ChatFinal; onCite: (c: ChatFinal["citations"][number]) => void }) {
  return (
    <>
      <AnswerText text={final.answer} citations={final.citations} onCite={onCite} />
      {final.evidence && !final.verified ? (
        <p className="mt-3 text-sm text-danger">This answer could not be linked to any source. Treat it with caution.</p>
      ) : null}
      {final.citations.length > 0 ? (
        <ul className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-sm">
          {final.citations.map((citation) => (
            <li key={citation.id}>
              <button type="button" onClick={() => onCite(citation)} className="font-mono text-interactive hover:underline">
                {citation.id} {citation.path}:{citation.start_line}–{citation.end_line}
              </button>
            </li>
          ))}
        </ul>
      ) : null}
    </>
  );
}

function CodeSearch({ repositoryId }: { repositoryId: string }) {
  const openCode = useOpenCode();
  const [query, setQuery] = useState("");
  const [result, setResult] = useState<{ state: "idle" } | { state: "loading" } | { state: "error"; message: string } | { state: "ready"; data: SearchResult }>({ state: "idle" });

  async function run(event: React.FormEvent) {
    event.preventDefault();
    if (!query.trim()) return;
    setResult({ state: "loading" });
    try {
      setResult({ state: "ready", data: await api.search(repositoryId, query.trim()) });
    } catch (cause) {
      setResult({ state: "error", message: errorMessage(cause) });
    }
  }

  return (
    <section aria-labelledby="search-title" className="mt-8">
      <h2 id="search-title" className="font-semibold">Search the code</h2>
      <form onSubmit={run} className="mt-3 flex gap-2">
        <Label htmlFor="code-search" className="sr-only">Search</Label>
        <input
          id="code-search"
          name="code_search"
          type="search"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="A function name or a question…"
          className="h-9 flex-1 rounded-control border border-line bg-surface px-3 text-foreground"
        />
        <Button type="submit" variant="outline">Search</Button>
      </form>
      {result.state === "loading" ? <Loading label="Searching…" /> : null}
      {result.state === "error" ? <ErrorState message={result.message} /> : null}
      {result.state === "ready" ? (
        result.data.results.length === 0 ? (
          <Empty>
            Nothing in this repository matches clearly.
            {result.data.closest_files.length > 0 ? ` Closest files: ${result.data.closest_files.join(", ")}.` : ""}
          </Empty>
        ) : (
          <ol className="mt-4 space-y-4">
            {result.data.results.map((hit) => (
              <li key={hit.chunk_id} className="border border-line">
                <button
                  type="button"
                  onClick={() => openCode({ path: hit.path, start: hit.start_line, end: hit.end_line })}
                  className="flex w-full items-baseline justify-between gap-3 border-b border-line px-3 py-2 text-left hover:bg-surface"
                >
                  <span className="font-mono text-sm text-interactive">{hit.symbol ?? hit.path}</span>
                  <span className="font-mono text-xs text-muted">
                    {hit.path}:{hit.start_line}–{hit.end_line}
                  </span>
                </button>
                <pre className="max-h-40 overflow-hidden px-3 py-2 font-mono text-xs text-muted">{hit.content}</pre>
              </li>
            ))}
          </ol>
        )
      ) : null}
    </section>
  );
}

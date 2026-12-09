"use client";

import Markdown from "react-markdown";
import type { Citation } from "@/lib/api";

const CITATION = /\[(S\d+(?:\s*,\s*S\d+)*)\]/g;

/** Model output as Markdown: no raw HTML, no images; citations become buttons. */
export function AnswerText({
  text,
  citations,
  onCite,
}: {
  text: string;
  citations: Citation[];
  onCite: (citation: Citation) => void;
}) {
  const byId = new Map(citations.map((c) => [c.id, c]));
  const linked = text.replace(CITATION, (_, ids: string) =>
    ids
      .split(",")
      .map((id) => id.trim())
      .map((id) => (byId.has(id) ? `[${id}](#cite-${id})` : ""))
      .join(" "),
  );
  return (
    <div className="answer space-y-3 leading-relaxed">
      <Markdown
        skipHtml
        disallowedElements={["img"]}
        components={{
          a({ href, children }) {
            const citation = href?.startsWith("#cite-") ? byId.get(href.slice(6)) : undefined;
            if (citation) {
              return (
                <button
                  type="button"
                  onClick={() => onCite(citation)}
                  title={`${citation.path}, lines ${citation.start_line}–${citation.end_line}`}
                  className="mx-0.5 inline-flex items-baseline rounded-control bg-evidence/25 px-1 font-mono text-xs text-foreground hover:bg-evidence/45"
                >
                  {citation.id}
                </button>
              );
            }
            const safe = href && /^https?:\/\//.test(href) ? href : undefined;
            return safe ? (
              <a href={safe} target="_blank" rel="noopener noreferrer nofollow" className="text-interactive underline">
                {children} <span className="text-muted">({new URL(safe).host})</span>
              </a>
            ) : (
              <span>{children}</span>
            );
          },
          code({ children }) {
            return <code className="rounded-control bg-surface px-1 font-mono text-[0.9em]">{children}</code>;
          },
          pre({ children }) {
            return <pre className="overflow-x-auto border border-line bg-surface p-3 font-mono text-sm">{children}</pre>;
          },
          ul({ children }) {
            return <ul className="list-disc space-y-1 pl-5">{children}</ul>;
          },
          ol({ children }) {
            return <ol className="list-decimal space-y-1 pl-5">{children}</ol>;
          },
        }}
      >
        {linked}
      </Markdown>
    </div>
  );
}

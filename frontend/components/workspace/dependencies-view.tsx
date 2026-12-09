"use client";

import { useDeferredValue, useState } from "react";
import { Empty, ErrorState, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useApi } from "@/hooks/use-api";
import { api, type NodeInfo } from "@/lib/api";
import { NODE_TYPES } from "@/lib/format";
import { useOpenCode } from "./code-panel";

const SECTIONS = [
  { key: "imports", title: "Imports", empty: "Imports nothing that was found." },
  { key: "imported_by", title: "Imported by", empty: "No file imports it." },
  { key: "calls", title: "Calls", empty: "Calls nothing that could be linked." },
  { key: "called_by", title: "Called by", empty: "No linked callers." },
  { key: "related", title: "Related files", empty: "No directly related files." },
] as const;

export function DependenciesView({
  repositoryId,
  node,
  onSelect,
}: {
  repositoryId: string;
  node: string | null;
  onSelect: (node: string) => void;
}) {
  const [result, retry] = useApi(node ? `${repositoryId}:${node}` : null, (signal) =>
    api.dependencies(repositoryId, node ?? "", signal),
  );
  return (
    <div className="max-w-5xl py-6">
      <NodePicker repositoryId={repositoryId} onSelect={onSelect} />
      {node === null ? (
        <Empty>Search for a file, class or function to see what it uses and what uses it.</Empty>
      ) : result.state === "loading" ? (
        <Loading label="Finding dependencies…" />
      ) : result.state === "error" ? (
        <ErrorState message={result.message} onRetry={retry} />
      ) : (
        <>
          <h2 className="mt-8 font-mono text-lg font-semibold break-all">{result.data.node.label}</h2>
          <p className="text-sm text-muted">
            {NODE_TYPES[result.data.node.type] ?? result.data.node.type}
            {result.data.node.path ? ` in ${result.data.node.path}` : ""}
          </p>
          <div className="mt-6 grid gap-8 md:grid-cols-2">
            {SECTIONS.map((section) => (
              <section key={section.key} aria-labelledby={`dep-${section.key}`}>
                <h3 id={`dep-${section.key}`} className="font-semibold">
                  {section.key === "imports" && result.data.node.type !== "File" ? "Imports of its file" : section.title} <span className="font-normal text-muted tabular-nums">({result.data[section.key].length})</span>
                </h3>
                {result.data[section.key].length === 0 ? (
                  <p className="mt-2 text-sm text-muted">{section.empty}</p>
                ) : (
                  <ul className="mt-2 divide-y divide-line border-y border-line">
                    {result.data[section.key].map((item) => (
                      <DependencyItem
                        key={item.id}
                        item={item}
                        referencePath={section.key === "imports" || section.key === "calls" ? result.data.node.path : item.path}
                        onExplore={onSelect}
                      />
                    ))}
                  </ul>
                )}
              </section>
            ))}
          </div>
        </>
      )}
    </div>
  );
}

function DependencyItem({
  item,
  referencePath,
  onExplore,
}: {
  item: NodeInfo;
  referencePath: string | null;
  onExplore: (node: string) => void;
}) {
  const openCode = useOpenCode();
  const external = item.type === "ExternalPackage";
  return (
    <li className="flex items-center gap-2 py-2">
      <div className="min-w-0 flex-1">
        {external ? (
          <span className="font-mono text-sm">{item.label}</span>
        ) : (
          <button type="button" onClick={() => onExplore(item.id)} className="max-w-full truncate text-left font-mono text-sm text-interactive hover:underline">
            {item.label}
          </button>
        )}
        <p className="truncate text-xs text-muted">
          {NODE_TYPES[item.type] ?? item.type}
          {item.path ? ` in ${item.path}` : ""}
        </p>
      </div>
      {item.line && referencePath ? (
        <Button variant="ghost" size="sm" className="font-mono text-xs" onClick={() => openCode({ path: referencePath, start: item.line })}>
          line {item.line}
        </Button>
      ) : null}
      {!external && item.path ? (
        <Button variant="ghost" size="sm" onClick={() => openCode({ path: item.path ?? "", start: item.start_line, end: item.end_line })}>
          View code
        </Button>
      ) : null}
    </li>
  );
}

function NodePicker({ repositoryId, onSelect }: { repositoryId: string; onSelect: (node: string) => void }) {
  const [text, setText] = useState("");
  const query = useDeferredValue(text.trim());
  const [matches] = useApi(query.length >= 2 ? `${repositoryId}:${query}` : null, (signal) =>
    api.searchNodes(repositoryId, query, signal),
  );
  const listId = "node-matches";
  return (
    <div className="relative max-w-xl">
      <Label htmlFor="node-search">File or symbol</Label>
      <Input
        id="node-search"
        name="node_search"
        type="search"
        value={text}
        onChange={(event) => setText(event.target.value)}
        placeholder="For example: Signer or signer.py…"
        autoComplete="off"
        spellCheck={false}
        className="mt-2 font-mono"
        aria-controls={listId}
      />
      {query.length >= 2 && matches.state === "ready" ? (
        matches.data.nodes.length === 0 ? (
          <p className="mt-2 text-sm text-muted">Nothing matches “{query}”.</p>
        ) : (
          <ul id={listId} className="mt-2 max-h-72 overflow-auto border border-line bg-surface">
            {matches.data.nodes.map((match) => (
              <li key={match.id}>
                <button
                  type="button"
                  onClick={() => {
                    onSelect(match.id);
                    setText("");
                  }}
                  className="flex w-full items-baseline gap-3 px-3 py-2 text-left hover:bg-line focus-visible:bg-line"
                >
                  <span className="font-mono text-sm">{match.label}</span>
                  <span className="truncate text-xs text-muted">
                    {NODE_TYPES[match.type] ?? match.type}
                    {match.path ? ` in ${match.path}` : ""}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )
      ) : null}
      {matches.state === "error" && query.length >= 2 ? <ErrorState message={matches.message} /> : null}
    </div>
  );
}

"use client";

import dynamic from "next/dynamic";
import { useState } from "react";
import { ErrorState, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { useApi } from "@/hooks/use-api";
import { api, type GraphNode } from "@/lib/api";
import { NODE_TYPES, formatNumber } from "@/lib/format";
import { useOpenCode } from "./code-panel";
import { topDirectories } from "./graph-layout";

// React Flow is large and needs the browser; load it with this tab only.
const GraphCanvas = dynamic(() => import("./graph-canvas").then((m) => m.GraphCanvas), {
  ssr: false,
  loading: () => <Loading label="Preparing the graph…" />,
});

const LIMIT = 300;

export function GraphView({ repositoryId, onExplore }: { repositoryId: string; onExplore: (node: string) => void }) {
  const [focus, setFocus] = useState<GraphNode | null>(null);
  const [directory, setDirectory] = useState("");
  const [selected, setSelected] = useState<GraphNode | null>(null);
  const [query, setQuery] = useState("");
  const level = focus ? "symbol" : "file";
  const key = `${repositoryId}:${level}:${focus?.id ?? ""}:${directory}`;
  const [graph, retry] = useApi(key, (signal) =>
    api.graph(repositoryId, { level, focus: focus?.id, directory: directory || undefined, limit: LIMIT }, signal),
  );
  const [allFiles] = useApi(`${repositoryId}:dirs`, (signal) => api.files(repositoryId, signal));
  const directories = allFiles.state === "ready" ? topDirectories(allFiles.data.files.map((f) => f.path)) : [];

  return (
    <div className="flex min-h-0 flex-1 flex-col border-t border-line lg:flex-row">
      <div className="flex min-h-[60vh] flex-1 flex-col">
        <div className="flex flex-wrap items-end gap-3 border-b border-line px-4 py-3 md:px-6">
          {focus ? (
            <div className="flex items-center gap-3">
              <Button variant="outline" size="sm" onClick={() => { setFocus(null); setSelected(null); }}>
                Back to files
              </Button>
              <span className="font-mono text-sm">Symbols in {focus.path}</span>
            </div>
          ) : (
            <div>
              <Label htmlFor="directory" className="text-sm">Folder</Label>
              <select
                id="directory"
                name="directory"
                value={directory}
                onChange={(event) => setDirectory(event.target.value)}
                className="mt-1 h-8 rounded-control border border-line bg-surface px-2 text-sm text-foreground"
              >
                <option value="">Whole repository</option>
                {directories.map((path) => (
                  <option key={path} value={path}>{path}</option>
                ))}
              </select>
            </div>
          )}
          <div>
            <Label htmlFor="graph-search" className="text-sm">Find in graph</Label>
            <input
              id="graph-search"
              name="graph_search"
              type="search"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              onKeyDown={(event) => {
                // Keyboard path to a node: type its name, press Enter to select the first match.
                if (event.key !== "Enter" || graph.state !== "ready") return;
                const needle = query.trim().toLowerCase();
                const match = graph.data.nodes.find((n) => (n.path ?? n.label).toLowerCase().includes(needle));
                if (needle && match) setSelected(match);
              }}
              aria-describedby="graph-search-hint"
              placeholder={focus ? "Symbol name…" : "File name…"}
              autoComplete="off"
              spellCheck={false}
              className="mt-1 h-8 w-56 rounded-control border border-line bg-surface px-2 text-sm text-foreground"
            />
          </div>
          <p id="graph-search-hint" className="sr-only">Press Enter to select the first match.</p>
          {graph.state === "ready" ? (
            <p className="ml-auto text-sm text-muted tabular-nums">
              {formatNumber(graph.data.nodes.length)} {focus ? "symbols" : "files"}
              {graph.data.hidden > 0
                ? `, ${formatNumber(graph.data.hidden)} less connected ones hidden`
                : ""}
            </p>
          ) : null}
        </div>
        <div className="relative h-[calc(100vh-15rem)] min-h-[420px]">
          {graph.state === "loading" ? <div className="px-6"><Loading label="Loading the graph…" /></div> : null}
          {graph.state === "error" ? <div className="px-6"><ErrorState message={graph.message} onRetry={retry} /></div> : null}
          {graph.state === "ready" && graph.data.nodes.length === 0 ? (
            <p className="px-6 py-6 text-muted">
              {focus ? "No symbols with links were found in this file." : "No source files with dependencies were found here."}
            </p>
          ) : null}
          {graph.state === "ready" && graph.data.nodes.length > 0 ? (
            <GraphCanvas graph={graph.data} query={query} selectedId={selected?.id ?? null} onSelect={setSelected} />
          ) : null}
        </div>
      </div>
      <NodeDetails
        node={selected}
        onExpand={(node) => { setFocus(node); setSelected(null); setQuery(""); }}
        onExplore={onExplore}
        canExpand={!focus}
      />
    </div>
  );
}

function NodeDetails({
  node,
  onExpand,
  onExplore,
  canExpand,
}: {
  node: GraphNode | null;
  onExpand: (node: GraphNode) => void;
  onExplore: (node: string) => void;
  canExpand: boolean;
}) {
  const openCode = useOpenCode();
  return (
    <aside aria-label="Selected node" className="w-full shrink-0 border-t border-line p-4 lg:w-80 lg:border-t-0 lg:border-l">
      {node === null ? (
        <p className="text-sm text-muted">Select a node to see where it is and what it connects to.</p>
      ) : (
        <>
          <p className="text-sm text-muted">{NODE_TYPES[node.type] ?? node.type}</p>
          <h2 className="mt-1 font-mono text-sm font-semibold break-all">{node.label}</h2>
          {node.path ? (
            <p className="mt-2 font-mono text-sm break-all text-muted">
              {node.path}
              {node.start_line ? `:${node.start_line}–${node.end_line}` : ""}
            </p>
          ) : null}
          {node.signature ? <pre className="mt-3 overflow-x-auto font-mono text-xs whitespace-pre-wrap">{node.signature}</pre> : null}
          {node.doc ? <p className="mt-3 text-sm">{node.doc}</p> : null}
          <p className="mt-3 text-sm text-muted tabular-nums">
            {node.type === "File" ? `${formatNumber(node.score)} file links` : `${formatNumber(node.score)} uses`}
          </p>
          <div className="mt-4 flex flex-col gap-2">
            {node.path ? (
              <Button variant="outline" size="sm" onClick={() => openCode({ path: node.path ?? "", start: node.start_line, end: node.end_line })}>
                View code
              </Button>
            ) : null}
            {canExpand && node.type === "File" ? (
              <Button variant="outline" size="sm" onClick={() => onExpand(node)}>
                Show symbols in this file
              </Button>
            ) : null}
            <Button variant="outline" size="sm" onClick={() => onExplore(node.id)}>
              Open in dependency explorer
            </Button>
          </div>
        </>
      )}
    </aside>
  );
}

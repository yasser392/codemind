"use client";

import {
  Background,
  Controls,
  Handle,
  MarkerType,
  MiniMap,
  Position,
  ReactFlow,
  type Edge,
  type Node,
  type NodeProps,
  useReactFlow,
} from "@xyflow/react";
import { Box, Braces, FileCode, FunctionSquare, Package } from "lucide-react";
import { memo, useEffect, useMemo } from "react";
import type { GraphData, GraphNode } from "@/lib/api";
import { cn } from "@/lib/utils";
import { NODE_HEIGHT, NODE_WIDTH, layoutGraph } from "./graph-layout";

type CodeNode = Node<{ node: GraphNode; name: string; dimmed: boolean }, "code">;

const ICONS = { File: FileCode, Class: Box, Function: FunctionSquare, Method: Braces, ExternalPackage: Package } as const;
// Shape differs by type, not only color: files are square, classes double-bordered,
// functions rounded, methods rounded and dashed.
const SHAPES: Record<string, string> = {
  File: "rounded-none",
  Class: "rounded-none border-double border-[3px]",
  Function: "rounded-full",
  Method: "rounded-full border-dashed",
};

const CodeNodeView = memo(function CodeNodeView({ data, selected }: NodeProps<CodeNode>) {
  const Icon = ICONS[data.node.type as keyof typeof ICONS] ?? FileCode;
  return (
    <div
      style={{ width: NODE_WIDTH, height: NODE_HEIGHT }}
      className={cn(
        "flex items-center gap-2 border bg-surface px-3 text-xs text-foreground",
        SHAPES[data.node.type] ?? "rounded-control",
        selected ? "border-interactive ring-2 ring-interactive" : "border-line",
        data.dimmed && "opacity-30",
      )}
      title={data.node.path ?? data.node.label}
    >
      <Handle type="target" position={Position.Left} className="!border-0 !bg-transparent" />
      <Icon aria-hidden="true" className="size-4 shrink-0 text-muted" />
      <span className="truncate font-mono">{data.name}</span>
      <Handle type="source" position={Position.Right} className="!border-0 !bg-transparent" />
    </div>
  );
});

const nodeTypes = { code: CodeNodeView };

export function GraphCanvas({
  graph,
  query,
  selectedId,
  onSelect,
}: {
  graph: GraphData;
  query: string;
  selectedId: string | null;
  onSelect: (node: GraphNode | null) => void;
}) {
  const positioned = useMemo(() => layoutGraph(graph), [graph]);
  const names = useMemo(() => displayNames(graph.nodes), [graph.nodes]);
  const needle = query.trim().toLowerCase();
  const nodes: CodeNode[] = useMemo(
    () =>
      positioned.map(({ node, x, y }) => ({
        id: node.id,
        type: "code",
        position: { x, y },
        selected: node.id === selectedId,
        data: {
          node,
          name: names.get(node.id) ?? node.label,
          dimmed: needle !== "" && !(node.path ?? node.label).toLowerCase().includes(needle),
        },
      })),
    [positioned, names, needle, selectedId],
  );
  const matches = useMemo(
    () => (needle ? nodes.filter((node) => !node.data.dimmed).map((node) => node.id) : []),
    [nodes, needle],
  );
  const edges: Edge[] = useMemo(
    () =>
      graph.edges.map((edge) => ({
        id: `${edge.source}->${edge.target}:${edge.type}`,
        source: edge.source,
        target: edge.target,
        markerEnd: { type: MarkerType.ArrowClosed, width: 14, height: 14 },
        style: { strokeDasharray: edge.type === "INHERITS" ? "4 3" : undefined },
        className: "codemind-edge",
      })),
    [graph.edges],
  );

  return (
    <ReactFlow
      nodes={nodes}
      edges={edges}
      nodeTypes={nodeTypes}
      onNodeClick={(_, node) => onSelect((node as CodeNode).data.node)}
      // Keyboard users select a focused node with Enter or Space.
      onSelectionChange={({ nodes: chosen }) => {
        const node = chosen[0] as CodeNode | undefined;
        if (node && node.id !== selectedId) onSelect(node.data.node);
      }}
      onPaneClick={() => onSelect(null)}
      nodesConnectable={false}
      nodesDraggable={false}
      fitView
      // Large graphs open at a readable zoom instead of fitting everything as tiny boxes.
      fitViewOptions={{ minZoom: 0.55, maxZoom: 1.2 }}
      minZoom={0.1}
      proOptions={{ hideAttribution: true }}
      className="codemind-graph"
      aria-label="Code graph"
    >
      <Background gap={24} size={1} className="codemind-graph-dots" />
      <Controls showInteractive={false} />
      <MiniMap pannable zoomable className="codemind-minimap" />
      <ZoomToMatches ids={matches} />
    </ReactFlow>
  );
}

/** Brings the nodes matching the search into view. */
function ZoomToMatches({ ids }: { ids: string[] }) {
  const flow = useReactFlow();
  const key = ids.join("|");
  useEffect(() => {
    if (!key) return;
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    void flow.fitView({ nodes: key.split("|").map((id) => ({ id })), maxZoom: 1.2, duration: reduced ? 0 : 300 });
  }, [key, flow]);
  return null;
}

/** Short names for nodes: the file name, with its folder when the name repeats
 * (two __init__.py files), or the symbol name without its class. */
export function displayNames(nodes: GraphNode[]): Map<string, string> {
  const counts = new Map<string, number>();
  const short = (node: GraphNode) =>
    node.type === "File" ? node.label : (node.label.split(".").at(-1) ?? node.label);
  for (const node of nodes) counts.set(short(node), (counts.get(short(node)) ?? 0) + 1);
  const names = new Map<string, string>();
  for (const node of nodes) {
    const name = short(node);
    if ((counts.get(name) ?? 0) > 1) {
      const qualified = node.type === "File" ? (node.path ?? name).split("/").slice(-2).join("/") : node.label;
      names.set(node.id, qualified);
    } else {
      names.set(node.id, name);
    }
  }
  return names;
}

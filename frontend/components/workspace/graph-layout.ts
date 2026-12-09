import dagre from "@dagrejs/dagre";
import type { GraphData, GraphNode } from "@/lib/api";

export const NODE_WIDTH = 200;
export const NODE_HEIGHT = 44;

export interface Positioned {
  node: GraphNode;
  x: number;
  y: number;
}

/** Left-to-right layered layout. Positions are node top-left corners. */
export function layoutGraph(graph: GraphData): Positioned[] {
  const layout = new dagre.graphlib.Graph();
  layout.setGraph({ rankdir: "LR", nodesep: 18, ranksep: 70, marginx: 20, marginy: 20 });
  layout.setDefaultEdgeLabel(() => ({}));
  for (const node of graph.nodes) layout.setNode(node.id, { width: NODE_WIDTH, height: NODE_HEIGHT });
  for (const edge of graph.edges) {
    if (edge.source !== edge.target) layout.setEdge(edge.source, edge.target);
  }
  dagre.layout(layout);
  return graph.nodes.map((node) => {
    const point = layout.node(node.id);
    return { node, x: point.x - NODE_WIDTH / 2, y: point.y - NODE_HEIGHT / 2 };
  });
}

/** Folders that contain the given files, for the directory filter. */
export function topDirectories(paths: (string | null)[], depth = 2): string[] {
  const found = new Set<string>();
  for (const path of paths) {
    if (!path) continue;
    const parts = path.split("/").slice(0, -1);
    for (let level = 1; level <= Math.min(depth, parts.length); level++) {
      found.add(parts.slice(0, level).join("/"));
    }
  }
  return [...found].toSorted();
}

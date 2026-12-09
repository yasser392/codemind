import { expect, test } from "vitest";
import { displayNames } from "@/components/workspace/graph-canvas";
import { layoutGraph, topDirectories } from "@/components/workspace/graph-layout";
import type { GraphNode } from "@/lib/api";

const node = (id: string, type: string, label: string, path: string): GraphNode => ({
  id,
  type,
  label,
  path,
  language: "python",
  start_line: null,
  end_line: null,
  signature: null,
  doc: null,
  score: 0,
});

test("dependencies are laid out left to right", () => {
  const nodes = [node("a", "File", "a.py", "a.py"), node("b", "File", "b.py", "b.py")];
  const [a, b] = layoutGraph({ nodes, edges: [{ source: "a", target: "b", type: "DEPENDS_ON" }], hidden: 0 });
  expect(a?.x).toBeLessThan(b?.x ?? 0);
});

test("repeated file names show their folder, symbols their short name", () => {
  const names = displayNames([
    node("1", "File", "__init__.py", "src/pkg/__init__.py"),
    node("2", "File", "__init__.py", "tests/__init__.py"),
    node("3", "Method", "Markup.escape", "src/pkg/__init__.py"),
    node("4", "File", "app.py", "src/app.py"),
  ]);
  expect([...names.values()]).toEqual(["pkg/__init__.py", "tests/__init__.py", "escape", "app.py"]);
});

test("folder filter lists two levels", () => {
  expect(topDirectories(["src/pkg/a.py", "src/pkg/sub/b.py", "README.md", "web/x.ts"])).toEqual([
    "src",
    "src/pkg",
    "web",
  ]);
});

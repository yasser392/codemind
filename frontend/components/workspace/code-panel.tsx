"use client";

import { createContext, use, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ErrorState, Loading } from "@/components/states";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { useApi } from "@/hooks/use-api";
import { api } from "@/lib/api";

export interface CodeLocation {
  path: string;
  start?: number | null;
  end?: number | null;
  /** Cited lines use the evidence color; plain locations a neutral mark. */
  cited?: boolean;
}

const CodePanelContext = createContext<(location: CodeLocation) => void>(() => {});

export function useOpenCode() {
  return use(CodePanelContext);
}

export function CodePanelProvider({ repositoryId, children }: { repositoryId: string; children: React.ReactNode }) {
  const [location, setLocation] = useState<CodeLocation | null>(null);
  const open = useCallback((next: CodeLocation) => setLocation(next), []);
  return (
    <CodePanelContext value={open}>
      {children}
      <Sheet open={location !== null} onOpenChange={(isOpen) => !isOpen && setLocation(null)}>
        <SheetContent side="right" className="w-full gap-0 border-line bg-background p-0 sm:max-w-3xl">
          {location ? <CodeView repositoryId={repositoryId} location={location} /> : null}
        </SheetContent>
      </Sheet>
    </CodePanelContext>
  );
}

function CodeView({ repositoryId, location }: { repositoryId: string; location: CodeLocation }) {
  const [file, retry] = useApi(`${repositoryId}:${location.path}`, (signal) =>
    api.fileContent(repositoryId, location.path, signal),
  );
  const first = location.start ?? null;
  const last = location.end ?? location.start ?? null;
  const range = first ? (last && last !== first ? `lines ${first}–${last}` : `line ${first}`) : "whole file";

  return (
    <>
      <SheetHeader className="border-b border-line">
        <SheetTitle className="font-mono text-sm break-all">{location.path}</SheetTitle>
        <SheetDescription>{range}</SheetDescription>
      </SheetHeader>
      <div className="min-h-0 flex-1 overflow-auto">
        {file.state === "loading" ? <Loading label="Loading the file…" /> : null}
        {file.state === "error" ? (
          <div className="px-4">
            <ErrorState message={file.message} onRetry={retry} />
          </div>
        ) : null}
        {file.state === "ready" ? (
          <CodeLines
            content={file.data.content}
            firstLine={file.data.start}
            mark={first ? [first, last ?? first] : null}
            cited={location.cited ?? false}
            truncated={file.data.end < file.data.total_lines}
          />
        ) : null}
      </div>
    </>
  );
}

export function CodeLines({
  content,
  firstLine,
  mark,
  cited,
  truncated,
}: {
  content: string;
  firstLine: number;
  mark: [number, number] | null;
  cited: boolean;
  truncated: boolean;
}) {
  const lines = useMemo(() => content.split("\n"), [content]);
  const markedRow = useRef<HTMLTableRowElement>(null);

  useEffect(() => {
    markedRow.current?.scrollIntoView({ block: "center" });
  }, [mark]);

  return (
    <>
      <table className="w-full border-collapse font-mono text-[13px] leading-6">
        <tbody>
          {lines.map((text, index) => {
            const number = firstLine + index;
            const marked = mark !== null && number >= mark[0] && number <= mark[1];
            return (
              <tr
                key={number}
                ref={mark && number === mark[0] ? markedRow : undefined}
                data-marked={marked || undefined}
                className={
                  marked
                    ? cited
                      ? "bg-evidence/25"
                      : "bg-interactive/10"
                    : undefined
                }
              >
                <td
                  aria-hidden="true"
                  className={`w-px select-none px-3 text-right align-top tabular-nums ${
                    marked ? (cited ? "text-foreground" : "text-interactive") : "text-muted"
                  }`}
                >
                  {number}
                </td>
                <td className="whitespace-pre pr-4 align-top">{text || " "}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {truncated ? <p className="px-4 py-3 text-sm text-muted">Only the first 2,000 lines are shown.</p> : null}
    </>
  );
}

"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { Empty, ErrorState, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useApi } from "@/hooks/use-api";
import { api, errorMessage, type IssuesResult } from "@/lib/api";
import { formatNumber } from "@/lib/format";
import { isConfigured, providerHeaders, useProvider } from "@/lib/provider-store";
import { AnswerText } from "./answer-text";
import { useOpenCode } from "./code-panel";

const LABEL = { tool_confirmed: "Tool-confirmed", potential: "Potential" } as const;
const SEVERITIES = ["high", "medium", "low"] as const;
const SELECT = "h-8 rounded-control border border-line bg-surface px-2 text-sm text-foreground";

export function IssuesView({ repositoryId }: { repositoryId: string }) {
  const provider = useProvider();
  const openCode = useOpenCode();
  const [data, retry] = useApi(`${repositoryId}:issues`, (signal) => api.issues(repositoryId, false, {}, signal));
  const [severity, setSeverity] = useState("");
  const [tool, setTool] = useState("");
  const [explaining, setExplaining] = useState(false);
  const [explanation, setExplanation] = useState<IssuesResult["explanation"]>(null);
  const [explainError, setExplainError] = useState<string | null>(null);

  const findings = useMemo(() => (data.state === "ready" ? data.data.findings : []), [data]);
  const visible = useMemo(
    () => findings.filter((f) => (!severity || f.severity === severity) && (!tool || f.tool === tool)),
    [findings, severity, tool],
  );
  const tools = useMemo(() => [...new Set(findings.map((f) => f.tool))].toSorted(), [findings]);

  if (data.state === "loading") return <Loading label="Loading findings…" />;
  if (data.state === "error") return <ErrorState message={data.message} onRetry={retry} />;

  async function explain() {
    if (!isConfigured(provider)) return;
    setExplaining(true);
    setExplainError(null);
    try {
      setExplanation((await api.issues(repositoryId, true, providerHeaders(provider))).explanation);
    } catch (cause) {
      setExplainError(errorMessage(cause));
    } finally {
      setExplaining(false);
    }
  }

  const tools_status = data.data.summary.tools ?? {};
  const total = data.data.summary.total ?? findings.length;
  return (
    <div className="py-6">
      <p className="max-w-prose text-sm text-muted">
        Findings from ruff and bandit (Python) and CodeMind&apos;s JavaScript and secret checks.
        Tool-confirmed means a tool reported it; potential means a heuristic did. Either way it
        is a signal to check, not a proven bug. The code was read, never run.
      </p>
      {Object.entries(tools_status).some(([, s]) => s !== "ok" && s !== "no_python_files") ? (
        <p className="mt-2 text-sm text-danger">
          Some checks did not complete: {Object.entries(tools_status).filter(([, s]) => s !== "ok").map(([t, s]) => `${t} (${s})`).join(", ")}.
        </p>
      ) : null}

      <section aria-labelledby="ai-explain" className="mt-6 max-w-3xl">
        <h2 id="ai-explain" className="sr-only">Explanation</h2>
        {isConfigured(provider) ? (
          <Button variant="outline" onClick={explain} disabled={explaining || findings.length === 0}>
            {explaining ? "Explaining…" : "Explain the most severe findings"}
          </Button>
        ) : (
          <p className="text-sm text-muted">
            <Link href="/settings" className="text-interactive underline">Configure a language model</Link> to get
            explanations of the findings.
          </p>
        )}
        {explainError ? <ErrorState message={explainError} /> : null}
        {explanation ? (
          <div className="mt-4 border-l-2 border-line pl-4">
            <AnswerText
              text={explanation.answer}
              citations={explanation.citations}
              onCite={(c) => openCode({ path: c.path, start: c.start_line, end: c.end_line, cited: true })}
            />
          </div>
        ) : null}
      </section>

      <div className="mt-8 flex flex-wrap items-end gap-4">
        <label className="text-sm">
          Severity{" "}
          <select name="severity" className={SELECT} value={severity} onChange={(e) => setSeverity(e.target.value)}>
            <option value="">All</option>
            {SEVERITIES.map((s) => (
              <option key={s} value={s}>{s}</option>
            ))}
          </select>
        </label>
        <label className="text-sm">
          Tool{" "}
          <select name="tool" className={SELECT} value={tool} onChange={(e) => setTool(e.target.value)}>
            <option value="">All</option>
            {tools.map((t) => (
              <option key={t} value={t}>{t}</option>
            ))}
          </select>
        </label>
        <p className="ml-auto text-sm text-muted tabular-nums">
          {formatNumber(visible.length)} shown
          {total > findings.length
            ? `, from the ${formatNumber(findings.length)} most severe of ${formatNumber(total)} findings`
            : ` of ${formatNumber(total)} findings`}
        </p>
      </div>

      {visible.length === 0 ? (
        <Empty>{findings.length === 0 ? "The checks found nothing." : "No findings match these filters."}</Empty>
      ) : (
        <Table className="mt-3">
          <TableHeader>
            <TableRow>
              <TableHead>Severity</TableHead>
              <TableHead>Finding</TableHead>
              <TableHead>Location</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {visible.slice(0, 300).map((finding) => (
              <TableRow key={finding.id} className="align-top">
                <TableCell>
                  <span className="capitalize">{finding.severity}</span>
                  <span className="block text-xs text-muted">{LABEL[finding.label]}</span>
                </TableCell>
                <TableCell className="max-w-xl whitespace-normal">
                  <p>{finding.message}</p>
                  <p className="font-mono text-xs text-muted">
                    {finding.tool} {finding.rule}
                  </p>
                  <pre className="mt-2 max-h-28 overflow-auto border border-line bg-surface p-2 font-mono text-xs">
                    {finding.snippet}
                  </pre>
                </TableCell>
                <TableCell>
                  <button
                    type="button"
                    className="font-mono text-xs text-interactive hover:underline"
                    onClick={() => openCode({ path: finding.path, start: finding.line, end: finding.end_line ?? finding.line })}
                  >
                    {finding.path}:{finding.line}
                  </button>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
      {visible.length > 300 ? (
        <p className="mt-2 text-sm text-muted">Showing the first 300. Use the filters to narrow the list.</p>
      ) : null}
    </div>
  );
}

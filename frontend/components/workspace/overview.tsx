"use client";

import { useEffect, useState } from "react";
import { ErrorState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { api, errorMessage, githubUrl, type Job, type Repository, type RepositorySummary } from "@/lib/api";
import { NODE_TYPES, SKIP_REASONS, STAGES, formatNumber, stageDetail } from "@/lib/format";
import { useOpenCode } from "./code-panel";

export function Overview({
  repository,
  onChanged,
  onExplore,
}: {
  repository: Repository;
  onChanged: () => void;
  onExplore: (node: string) => void;
}) {
  const [jobId, setJobId] = useState(repository.latest_job_id);
  const job = useJob(repository.status === "ready" && jobId === repository.latest_job_id ? null : jobId, onChanged);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  async function analyzeAgain() {
    setError(null);
    setNotice(null);
    try {
      const started = await api.analyze(githubUrl(repository), repository.ref);
      if (started.job_id === repository.latest_job_id && repository.status === "ready") {
        setNotice("No new commits since the last analysis.");
        return;
      }
      setJobId(started.job_id);
    } catch (cause) {
      setError(errorMessage(cause));
    }
  }

  const running = job !== null && job.stage !== "done" && job.stage !== "failed";
  return (
    <div className="max-w-4xl py-6">
      {job && job.stage !== "done" ? <AnalysisProgress job={job} /> : null}
      {error ? <ErrorState message={error} /> : null}
      {repository.summary && !running ? (
        <Summary summary={repository.summary} onExplore={onExplore} />
      ) : null}
      {!running ? (
        <div className="mt-8 flex flex-wrap items-center gap-4">
          <Button variant="outline" onClick={analyzeAgain}>
            {repository.status === "ready" ? "Check for new commits" : "Analyze again"}
          </Button>
          {notice ? (
            <p role="status" className="text-sm text-muted">
              {notice}
            </p>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

/** Polls a job until it finishes. Calls onFinished once when it does. */
function useJob(jobId: string | null, onFinished: () => void): Job | null {
  const [job, setJob] = useState<Job | null>(null);
  useEffect(() => {
    if (!jobId) return;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try {
        const next = await api.job(jobId);
        if (stopped) return;
        setJob(next);
        if (next.stage === "done" || next.stage === "failed") {
          onFinished();
          return;
        }
      } catch {
        // Keep the last known state; the next poll may succeed.
      }
      if (!stopped) timer = setTimeout(poll, 1000);
    };
    void poll();
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [jobId, onFinished]);
  return job;
}

export function AnalysisProgress({ job }: { job: Job }) {
  if (job.stage === "failed") {
    return (
      <div role="alert" className="border-l-2 border-danger py-1 pl-4">
        <p className="font-medium">The analysis failed.</p>
        <p className="mt-1 text-danger">{job.error?.message ?? "No reason was given."}</p>
      </div>
    );
  }
  const currentIndex = STAGES.findIndex((item) => item.stage === job.stage);
  return (
    <section aria-label="Analysis progress">
      <h2 className="font-semibold">Analyzing</h2>
      <ol className="mt-3 space-y-2" aria-live="polite">
        {STAGES.map((item, index) => {
          if (item.stage === "preparing_model" && job.stage !== "preparing_model") return null;
          const state = index < currentIndex ? "done" : index === currentIndex ? "current" : "waiting";
          return (
            <li key={item.stage} className={state === "waiting" ? "text-muted" : undefined} aria-current={state === "current" ? "step" : undefined}>
              <span className="inline-block w-5 font-mono" aria-hidden="true">
                {state === "done" ? "✓" : state === "current" ? "›" : " "}
              </span>
              {item.label}
              {state === "current" && stageDetail(job) ? <span className="text-muted">: {stageDetail(job)}</span> : null}
              <span className="sr-only">{state === "done" ? " (done)" : state === "current" ? " (in progress)" : ""}</span>
            </li>
          );
        })}
      </ol>
    </section>
  );
}

function Summary({ summary, onExplore }: { summary: RepositorySummary; onExplore: (node: string) => void }) {
  const openCode = useOpenCode();
  const calls = summary.calls;
  const callTotal = calls ? calls.resolved + calls.external + calls.unresolved : 0;
  const languages = Object.entries(summary.languages).toSorted((a, b) => b[1] - a[1]);
  const skipped = Object.entries(summary.skipped);

  return (
    <div className="grid gap-10 lg:grid-cols-[2fr_3fr]">
      <section aria-labelledby="facts">
        <h2 id="facts" className="font-semibold">
          What was analyzed
        </h2>
        <dl className="mt-3 grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 tabular-nums">
          <dt className="text-muted">Files</dt>
          <dd>{formatNumber(summary.files)}</dd>
          <dt className="text-muted">Lines</dt>
          <dd>{formatNumber(summary.lines)}</dd>
          <dt className="text-muted">Classes</dt>
          <dd>{formatNumber(summary.classes)}</dd>
          <dt className="text-muted">Functions and methods</dt>
          <dd>{formatNumber(summary.functions)}</dd>
          <dt className="text-muted">External packages</dt>
          <dd>{formatNumber(summary.packages)}</dd>
          {calls && callTotal > 0 ? (
            <>
              <dt className="text-muted">Calls linked</dt>
              <dd>
                {formatNumber(calls.resolved)} of {formatNumber(callTotal)}
                <span className="block text-sm text-muted">
                  {formatNumber(calls.external)} go to libraries. Calls on variables are not linked.
                </span>
              </dd>
            </>
          ) : null}
        </dl>
        <h3 className="mt-6 font-semibold">Languages</h3>
        <ul className="mt-2 space-y-1 tabular-nums">
          {languages.map(([language, count]) => (
            <li key={language} className="flex justify-between gap-4">
              <span className="capitalize">{language}</span>
              <span className="text-muted">{formatNumber(count)} files</span>
            </li>
          ))}
        </ul>
        {skipped.length > 0 ? (
          <>
            <h3 className="mt-6 font-semibold">Skipped files</h3>
            <ul className="mt-2 space-y-1 tabular-nums">
              {skipped.map(([reason, count]) => (
                <li key={reason} className="flex justify-between gap-4">
                  <span>{SKIP_REASONS[reason] ?? reason}</span>
                  <span className="text-muted">{formatNumber(count)}</span>
                </li>
              ))}
            </ul>
          </>
        ) : null}
        {summary.parse_errors > 0 ? (
          <p className="mt-6 text-sm text-muted">
            {formatNumber(summary.parse_errors)} files could not be parsed and have no symbols.
          </p>
        ) : null}
        {!summary.vector_search ? (
          <p className="mt-6 text-sm text-muted">
            {summary.vector_error ?? "Search uses keywords and the code graph only."}
          </p>
        ) : null}
        {summary.chunks_dropped > 0 ? (
          <p className="mt-2 text-sm text-muted">
            {formatNumber(summary.chunks_dropped)} parts of less connected files were left out of search.
          </p>
        ) : null}
      </section>
      <section aria-labelledby="central">
        <h2 id="central" className="font-semibold">
          Most used components
        </h2>
        <p className="mt-1 text-sm text-muted">Ranked by how many places call, import or extend them.</p>
        {summary.central.length === 0 ? (
          <p className="mt-3 text-muted">No links between symbols were found.</p>
        ) : (
          <ol className="mt-3 divide-y divide-line border-y border-line">
            {summary.central.map((node) => (
              <li key={node.id} className="flex items-center gap-3 py-2">
                <div className="min-w-0 flex-1">
                  <button
                    type="button"
                    className="max-w-full truncate text-left font-mono text-sm text-interactive hover:underline"
                    onClick={() => onExplore(node.id)}
                  >
                    {node.label}
                  </button>
                  <p className="truncate text-sm text-muted">
                    {NODE_TYPES[node.type] ?? node.type} in {node.path}
                  </p>
                </div>
                <span className="text-sm text-muted tabular-nums">{formatNumber(node.score)} uses</span>
                {node.path ? (
                  <Button variant="ghost" size="sm" onClick={() => openCode({ path: node.path ?? "" })}>
                    View file
                  </Button>
                ) : null}
              </li>
            ))}
          </ol>
        )}
      </section>
    </div>
  );
}

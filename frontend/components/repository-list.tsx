"use client";

import Link from "next/link";
import { useState } from "react";
import { Empty, ErrorState, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import { useApi } from "@/hooks/use-api";
import { api, errorMessage, type Repository } from "@/lib/api";
import { formatDate, formatNumber, shortSha } from "@/lib/format";

const STATUS = { analyzing: "Analyzing…", ready: "Ready", failed: "Analysis failed" } as const;

export function RepositoryList() {
  const [repositories, retry] = useApi("all", (signal) => api.repositories(signal));
  const [deleted, setDeleted] = useState<Set<string>>(new Set());

  if (repositories.state === "loading") return <Loading label="Loading repositories…" />;
  if (repositories.state === "error") return <ErrorState message={repositories.message} onRetry={retry} />;
  const visible = repositories.data.filter((repository) => !deleted.has(repository.id));
  if (visible.length === 0) return <Empty>No repositories yet. Analyze one above to start.</Empty>;

  return (
    <ul className="mt-3 divide-y divide-line border-y border-line">
      {visible.map((repository) => (
        <RepositoryRow
          key={repository.id}
          repository={repository}
          onDeleted={() => setDeleted((current) => new Set(current).add(repository.id))}
        />
      ))}
    </ul>
  );
}

function RepositoryRow({ repository, onDeleted }: { repository: Repository; onDeleted: () => void }) {
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const summary = repository.summary;

  async function remove() {
    try {
      await api.deleteRepository(repository.id);
      onDeleted();
    } catch (cause) {
      setError(errorMessage(cause));
      setConfirming(false);
    }
  }

  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-1 py-3">
      <div className="min-w-0 flex-1">
        <Link href={`/repo/${repository.id}`} className="font-medium text-interactive hover:underline">
          {repository.owner}/{repository.name}
        </Link>
        <p className="text-sm text-muted">
          <span className="font-mono">
            {repository.ref}
            {repository.commit_sha ? ` at ${shortSha(repository.commit_sha)}` : ""}
          </span>
          {summary ? `, ${formatNumber(summary.files)} files and ${formatNumber(summary.symbols)} symbols` : ""}
        </p>
        {repository.analyzed_at ? (
          <p className="text-sm text-muted">Analyzed {formatDate(repository.analyzed_at)}</p>
        ) : null}
        {error ? (
          <p role="alert" className="text-sm text-danger">
            {error}
          </p>
        ) : null}
      </div>
      <span className="text-sm text-muted">{STATUS[repository.status]}</span>
      {confirming ? (
        <span className="flex items-center gap-2">
          <Button variant="destructive" size="sm" onClick={remove}>
            Delete {repository.name}
          </Button>
          <Button variant="ghost" size="sm" onClick={() => setConfirming(false)}>
            Keep
          </Button>
        </span>
      ) : (
        <Button variant="ghost" size="sm" onClick={() => setConfirming(true)}>
          Delete
        </Button>
      )}
    </li>
  );
}

import type { Job, JobStage } from "./api";

const numberFormat = new Intl.NumberFormat("en");

export function formatNumber(value: number): string {
  return numberFormat.format(value);
}

export function formatDate(value: string): string {
  return new Intl.DateTimeFormat("en", { dateStyle: "medium", timeStyle: "short" }).format(new Date(value));
}

export const STAGES: { stage: JobStage; label: string }[] = [
  { stage: "queued", label: "Waiting for a free slot" },
  { stage: "fetching", label: "Downloading from GitHub" },
  { stage: "extracting", label: "Unpacking files" },
  { stage: "parsing", label: "Reading code" },
  { stage: "building_graph", label: "Building the code graph" },
  { stage: "checking", label: "Running code checks" },
  { stage: "preparing_model", label: "Loading the search model" },
  { stage: "embedding", label: "Indexing for search" },
];

export function stageDetail(job: Job): string | null {
  if (job.progress_total === null) {
    return job.stage === "preparing_model" ? "The first run downloads about 0.5 GB." : null;
  }
  const unit = job.stage === "parsing" ? "files" : "parts";
  return `${formatNumber(job.progress_current ?? 0)} of ${formatNumber(job.progress_total)} ${unit}`;
}

export const SKIP_REASONS: Record<string, string> = {
  ignored: "Dependencies and generated files",
  secret: "Possible secrets",
  binary: "Binary files",
  too_large: "Too large",
  unsupported: "Unsupported file types",
  special: "Links and special files",
};

export const NODE_TYPES: Record<string, string> = {
  File: "File",
  Class: "Class",
  Function: "Function",
  Method: "Method",
  ExternalPackage: "Package",
};

export function shortSha(sha: string | null): string {
  return sha ? sha.slice(0, 7) : "";
}

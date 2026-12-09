import { render, screen } from "@testing-library/react";
import { expect, test } from "vitest";
import { AnalysisProgress } from "@/components/workspace/overview";
import type { Job } from "@/lib/api";

const job = (overrides: Partial<Job>): Job => ({
  id: "j",
  repository_id: "r",
  stage: "queued",
  progress_current: null,
  progress_total: null,
  error: null,
  ...overrides,
});

test("shows the real stage and file counts", () => {
  render(<AnalysisProgress job={job({ stage: "parsing", progress_current: 12, progress_total: 91 })} />);
  const current = screen.getByText(/Reading code/).closest("li");
  expect(current).toHaveAttribute("aria-current", "step");
  expect(current).toHaveTextContent("12 of 91 files");
  expect(screen.getByText(/Unpacking files/).closest("li")).toHaveTextContent("(done)");
  expect(screen.queryByText(/Loading the search model/)).not.toBeInTheDocument();
});

test("explains the first model download only while it happens", () => {
  render(<AnalysisProgress job={job({ stage: "preparing_model" })} />);
  expect(screen.getByText(/Loading the search model/).closest("li")).toHaveTextContent("about 0.5 GB");
});

test("shows why an analysis failed", () => {
  const error = { code: "too_many_files", message: "The repository has more than 3,000 files." };
  render(<AnalysisProgress job={job({ stage: "failed", error })} />);
  expect(screen.getByRole("alert")).toHaveTextContent("more than 3,000 files");
});

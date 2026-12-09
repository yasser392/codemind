import { expect, test } from "@playwright/test";

const API = "http://localhost:8000/api";

test("home → analyze → live progress → overview", async ({ page }) => {
  const errors: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error") errors.push(message.text());
  });

  let jobPolls = 0;
  let finished = false;
  const repository = (ready: boolean) => ({
    id: "r1",
    owner: "pallets",
    name: "itsdangerous",
    ref: "main",
    commit_sha: ready ? "672971d66a2ef9f85151e53283113f33d642dabd" : null,
    status: ready ? "ready" : "analyzing",
    latest_job_id: "j1",
    analyzed_at: ready ? "2026-12-09T05:00:00Z" : null,
    summary: ready
      ? {
          files: 31, lines: 2615, languages: { python: 15, markdown: 4, text: 12 }, skipped: { unsupported: 18 },
          symbols: 144, classes: 29, functions: 115, packages: 19,
          calls: { resolved: 101, external: 122, unresolved: 143 }, parse_errors: 0,
          central: [{ id: "sym:src/itsdangerous/encoding.py::want_bytes", label: "want_bytes", type: "Function", path: "src/itsdangerous/encoding.py", score: 23 }],
          chunks: 190, chunks_dropped: 0, vector_search: true, vector_error: null,
        }
      : null,
  });

  await page.route(`${API}/**`, async (route) => {
    const url = new URL(route.request().url());
    const path = url.pathname.replace("/api", "");
    if (route.request().method() === "OPTIONS") return route.fulfill({ status: 204 });
    if (path === "/repositories" && route.request().method() === "GET") return route.fulfill({ json: [] });
    if (path === "/repositories/analyze") {
      expect(route.request().postDataJSON()).toEqual({ url: "https://github.com/pallets/itsdangerous", ref: null });
      return route.fulfill({ status: 202, json: { repository_id: "r1", job_id: "j1" } });
    }
    if (path === "/jobs/j1") {
      jobPolls += 1;
      finished = jobPolls >= 3;
      return route.fulfill({
        json: finished
          ? { id: "j1", repository_id: "r1", stage: "done", progress_current: null, progress_total: null, error: null }
          : { id: "j1", repository_id: "r1", stage: "parsing", progress_current: 3, progress_total: 10, error: null },
      });
    }
    if (path === "/repositories/r1") return route.fulfill({ json: repository(finished) });
    return route.fulfill({ status: 404, json: { error: { code: "not_found", message: "Not mocked" } } });
  });

  await page.goto("/");
  await expect(page.getByText("No repositories yet.")).toBeVisible();
  await page.getByLabel("Repository address").fill("https://github.com/pallets/itsdangerous");
  await page.getByRole("button", { name: "Analyze repository" }).click();

  await expect(page).toHaveURL(/\/repo\/r1$/);
  await expect(page.getByText("3 of 10 files")).toBeVisible();
  await expect(page.getByRole("heading", { name: "What was analyzed" })).toBeVisible({ timeout: 10_000 });
  await expect(page.getByText("main at 672971d")).toBeVisible();
  await expect(page.getByRole("button", { name: "want_bytes" })).toBeVisible();
  expect(errors).toEqual([]);
});

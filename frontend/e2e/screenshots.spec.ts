import { test } from "@playwright/test";

// Real screenshots for the README, from the running app (make dev) and a real analysis.
// Run with: SCREENSHOTS=1 REPO_ID=<id> npx playwright test screenshots.spec.ts
const repo = process.env.REPO_ID ?? "";
const out = "../docs/screenshots";

test.use({ viewport: { width: 1280, height: 800 } });

test("capture", async ({ page }) => {
  test.skip(!repo, "REPO_ID is required");
  await page.goto("/");
  await page.waitForLoadState("networkidle");
  await page.screenshot({ path: `${out}/home.png` });

  await page.goto(`/repo/${repo}`);
  await page.getByRole("heading", { name: "What was analyzed" }).waitFor();
  await page.screenshot({ path: `${out}/overview.png` });

  await page.goto(`/repo/${repo}?tab=graph`);
  await page.locator(".react-flow__node").first().waitFor();
  await page.getByLabel("Folder").selectOption("src/click");
  await page.waitForTimeout(800);
  await page.locator(".react-flow__node").filter({ hasText: "core.py" }).first().click();
  await page.waitForTimeout(500);
  await page.screenshot({ path: `${out}/graph.png` });

  await page.goto(`/repo/${repo}?tab=dependencies&node=${encodeURIComponent("sym:src/click/utils.py::echo")}`);
  await page.getByRole("heading", { name: "Called by" }).first().waitFor();
  await page.screenshot({ path: `${out}/dependencies.png` });

  await page.goto(`/repo/${repo}?tab=chat`);
  await page.getByPlaceholder("A function name or a question…").fill("How are command line options parsed?");
  await page.getByRole("button", { name: "Search" }).click();
  await page.locator("ol li pre").first().waitFor();
  await page.screenshot({ path: `${out}/search.png` });

  await page.goto(`/repo/${repo}?tab=issues`);
  await page.getByRole("table").waitFor();
  await page.screenshot({ path: `${out}/issues.png` });
});

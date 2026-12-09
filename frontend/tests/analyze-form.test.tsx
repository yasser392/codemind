import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, test, vi } from "vitest";
import { AnalyzeForm } from "@/components/analyze-form";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

beforeEach(() => push.mockReset());

function submit(value: string) {
  render(<AnalyzeForm />);
  fireEvent.change(screen.getByLabelText("Repository address"), { target: { value } });
  fireEvent.click(screen.getByRole("button", { name: "Analyze repository" }));
}

test("rejects an address that is not a GitHub repository without calling the API", async () => {
  const fetchMock = vi.fn();
  vi.stubGlobal("fetch", fetchMock);
  submit("https://gitlab.com/a/b");
  expect(await screen.findByRole("alert")).toHaveTextContent("https://github.com/owner/repository");
  expect(fetchMock).not.toHaveBeenCalled();
});

test("starts the analysis and opens the repository", async () => {
  const fetchMock = vi.fn(async () => Response.json({ repository_id: "r1", job_id: "j1" }, { status: 202 }));
  vi.stubGlobal("fetch", fetchMock);
  submit("https://github.com/pallets/itsdangerous");
  await waitFor(() => expect(push).toHaveBeenCalledWith("/repo/r1"));
  const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
  expect(url).toBe("http://localhost:8000/api/repositories/analyze");
  expect(JSON.parse(String(init.body))).toEqual({ url: "https://github.com/pallets/itsdangerous", ref: null });
});

test("shows the backend's explanation when GitHub refuses", async () => {
  const body = { error: { code: "repository_not_found", message: "a/b does not exist or is not public." } };
  vi.stubGlobal("fetch", vi.fn(async () => Response.json(body, { status: 404 })));
  submit("https://github.com/a/b");
  expect(await screen.findByRole("alert")).toHaveTextContent("a/b does not exist or is not public.");
  expect(push).not.toHaveBeenCalled();
});

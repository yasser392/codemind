import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { ProviderSettingsForm } from "@/components/provider-settings";
import { forgetProvider } from "@/lib/provider-store";

const KEY = "gsk_" + "a".repeat(24);

afterEach(() => {
  act(() => forgetProvider());
  localStorage.clear();
});

function fillAndCheck(models = ["llama-3.3-70b", "gemma2-9b"]) {
  const fetchMock = vi.fn(async () => Response.json({ ok: true, models, message: "Connected." }));
  vi.stubGlobal("fetch", fetchMock);
  render(<ProviderSettingsForm />);
  fireEvent.change(screen.getByLabelText("Provider"), { target: { value: "groq" } });
  fireEvent.change(screen.getByLabelText(/^API key/), { target: { value: KEY } });
  fireEvent.click(screen.getByRole("button", { name: "Check connection" }));
  return fetchMock;
}

test("checking the connection sends the key in headers and lists the models", async () => {
  const fetchMock = fillAndCheck();
  expect(await screen.findByText("Connected. 2 models available.")).toBeInTheDocument();
  const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
  expect(url).toBe("http://localhost:8000/api/providers/validate");
  expect(init.headers).toMatchObject({ "X-LLM-Provider": "groq", "X-LLM-Key": KEY });
  expect(init.body).toBe("{}");
});

test("no model is chosen for the user: the first in the list may not be a chat model", async () => {
  fillAndCheck(["allam-2-7b", "llama-3.3-70b", "whisper-large-v3"]);
  await screen.findByText(/Connected/);
  const select = screen.getByLabelText("Model") as HTMLSelectElement;
  expect(select.value).toBe("");
  expect(screen.getByRole("option", { name: "Choose a model…" })).toBeInTheDocument();
  expect(select).toBeRequired();
});

test("the key stays in memory unless the user asks to remember it", async () => {
  fillAndCheck();
  await screen.findByText(/Connected/);
  fireEvent.change(screen.getByLabelText("Model"), { target: { value: "llama-3.3-70b" } });
  fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
  expect(await screen.findByText("Saved for this visit.")).toBeInTheDocument();
  expect(localStorage.getItem("codemind-provider")).toBeNull();
  expect(screen.getByLabelText(/^API key/)).toHaveAttribute("placeholder", "Saved: gsk…aaaa");
});

test("remembered settings can be forgotten", async () => {
  fillAndCheck();
  await screen.findByText(/Connected/);
  fireEvent.change(screen.getByLabelText("Model"), { target: { value: "llama-3.3-70b" } });
  fireEvent.click(screen.getByLabelText("Remember on this device"));
  fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
  await waitFor(() => expect(localStorage.getItem("codemind-provider")).toContain(KEY));
  fireEvent.click(screen.getByRole("button", { name: "Forget key" }));
  await waitFor(() => expect(localStorage.getItem("codemind-provider")).toBeNull());
});

test("a rejected key shows the provider's explanation", async () => {
  const body = { error: { code: "provider_auth", message: "Groq rejected the API key. Check it in Settings." } };
  vi.stubGlobal("fetch", vi.fn(async () => Response.json(body, { status: 401 })));
  render(<ProviderSettingsForm />);
  fireEvent.change(screen.getByLabelText("Provider"), { target: { value: "groq" } });
  fireEvent.change(screen.getByLabelText(/^API key/), { target: { value: KEY } });
  fireEvent.click(screen.getByRole("button", { name: "Check connection" }));
  expect(await screen.findByText("Groq rejected the API key. Check it in Settings.")).toBeInTheDocument();
});

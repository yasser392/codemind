"use client";

import { useState, useSyncExternalStore } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { errorMessage, api } from "@/lib/api";
import {
  PROVIDERS,
  type ProviderId,
  forgetProvider,
  maskKey,
  providerHeaders,
  saveProvider,
  useProvider,
} from "@/lib/provider-store";

const DEFAULT_URLS: Partial<Record<ProviderId, string>> = { ollama: "http://localhost:11434/v1" };
const SELECT = "mt-2 h-9 w-full rounded-control border border-line bg-surface px-2 text-foreground";

const noop = () => () => {};

export function ProviderSettingsForm() {
  // Saved settings live in the browser, so the form starts there, not on the server.
  const mounted = useSyncExternalStore(noop, () => true, () => false);
  return mounted ? <Form /> : null;
}

function Form() {
  const saved = useProvider();
  const [provider, setProvider] = useState<ProviderId>(saved?.provider ?? "gemini");
  const [apiKey, setApiKey] = useState("");
  const [baseUrl, setBaseUrl] = useState(saved?.baseUrl ?? "");
  const [model, setModel] = useState(saved?.model ?? "");
  const [remember, setRemember] = useState(saved?.remember ?? false);
  const [models, setModels] = useState<string[]>([]);
  const [status, setStatus] = useState<{ ok: boolean; message: string } | null>(null);
  const [checking, setChecking] = useState(false);
  const info = PROVIDERS.find((p) => p.id === provider) ?? PROVIDERS[0];
  const key = apiKey || (saved?.provider === provider ? saved.apiKey : "");
  const url = baseUrl || DEFAULT_URLS[provider] || "";

  async function validate() {
    setChecking(true);
    setStatus(null);
    try {
      const result = await api.validateProvider(providerHeaders({ provider, apiKey: key, model, baseUrl: url }));
      // No model is picked automatically: lists are sorted by name, and the first entry
      // can be a speech or safety model that cannot answer questions.
      setModels(result.models);
      setStatus({
        ok: true,
        message: `Connected. ${result.models.length} ${result.models.length === 1 ? "model" : "models"} available.`,
      });
    } catch (cause) {
      setStatus({ ok: false, message: errorMessage(cause) });
    } finally {
      setChecking(false);
    }
  }

  function save(event: React.FormEvent) {
    event.preventDefault();
    saveProvider({ provider, apiKey: key, model: model.trim(), baseUrl: info.needsUrl ? url : "", remember });
    setApiKey("");
    setStatus({ ok: true, message: remember ? "Saved on this device." : "Saved for this visit." });
  }

  return (
    <form onSubmit={save} className="mt-8 space-y-6">
      <div>
        <Label htmlFor="provider">Provider</Label>
        <select
          id="provider"
          name="provider"
          className={SELECT}
          value={provider}
          onChange={(event) => {
            setProvider(event.target.value as ProviderId);
            setModels([]);
            setModel("");
            setStatus(null);
          }}
        >
          {PROVIDERS.map((p) => (
            <option key={p.id} value={p.id}>
              {p.label}
            </option>
          ))}
        </select>
      </div>

      {info.needsUrl ? (
        <div>
          <Label htmlFor="base-url">Base URL</Label>
          <Input
            id="base-url"
            name="base_url"
            type="url"
            inputMode="url"
            className="mt-2 font-mono"
            value={url}
            onChange={(event) => setBaseUrl(event.target.value)}
            placeholder="https://example.com/v1…"
            autoComplete="off"
            spellCheck={false}
            required={provider === "custom"}
          />
          <p className="mt-1 text-sm text-muted">The address of an OpenAI-compatible API, ending in /v1.</p>
        </div>
      ) : null}

      <div>
        <Label htmlFor="api-key">API key{info.needsKey ? "" : " (if the service needs one)"}</Label>
        <Input
          id="api-key"
          name="api_key"
          type="password"
          className="mt-2 font-mono"
          value={apiKey}
          onChange={(event) => setApiKey(event.target.value)}
          placeholder={saved?.provider === provider && saved.apiKey ? `Saved: ${maskKey(saved.apiKey)}` : "Paste your key…"}
          autoComplete="off"
          spellCheck={false}
        />
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <Button type="button" variant="outline" onClick={validate} disabled={checking || (info.needsKey && !key)}>
          {checking ? "Checking…" : "Check connection"}
        </Button>
        {status ? (
          <p role="status" className={status.ok ? "text-sm text-muted" : "text-sm text-danger"}>
            {status.message}
          </p>
        ) : null}
      </div>

      <div>
        <Label htmlFor="model">Model</Label>
        {models.length > 0 ? (
          <select
            id="model"
            name="model"
            className={SELECT}
            value={model}
            onChange={(event) => setModel(event.target.value)}
            required
          >
            <option value="" disabled>
              Choose a model…
            </option>
            {models.map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
          </select>
        ) : (
          <Input
            id="model"
            name="model"
            className="mt-2 font-mono"
            value={model}
            onChange={(event) => setModel(event.target.value)}
            placeholder="Check the connection to list models, or type a name…"
            autoComplete="off"
            spellCheck={false}
          />
        )}
      </div>

      <div className="flex items-start gap-3">
        <input
          id="remember"
          name="remember"
          type="checkbox"
          checked={remember}
          onChange={(event) => setRemember(event.target.checked)}
          className="mt-1 size-4 accent-[var(--interactive)]"
        />
        <div>
          <Label htmlFor="remember">Remember on this device</Label>
          <p className="text-sm text-muted">
            Stores the key in this browser&apos;s local storage. Leave it off to keep the key in
            memory until you close or reload the page.
          </p>
        </div>
      </div>

      <div className="flex flex-wrap gap-3">
        <Button type="submit" disabled={!model.trim() || (info.needsKey && !key) || (provider === "custom" && !url)}>
          Save settings
        </Button>
        {saved ? (
          <Button
            type="button"
            variant="outline"
            onClick={() => {
              forgetProvider();
              setStatus({ ok: true, message: "Key forgotten." });
            }}
          >
            Forget key
          </Button>
        ) : null}
      </div>

      <section aria-labelledby="privacy" className="border-t border-line pt-6 text-sm text-muted">
        <h2 id="privacy" className="font-medium text-foreground">
          Where your key and questions go
        </h2>
        <p className="mt-2 max-w-prose">
          The key is sent with each chat request to the CodeMind backend on this computer, which
          passes it to the provider and never stores or logs it. Questions and code excerpts are
          sent to the provider you choose. Free tiers may use them to improve their products.
        </p>
      </section>
    </form>
  );
}

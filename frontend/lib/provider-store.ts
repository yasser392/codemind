"use client";

import { useSyncExternalStore } from "react";

export const PROVIDERS = [
  { id: "anthropic", label: "Anthropic (Claude)", needsKey: true, needsUrl: false },
  { id: "gemini", label: "Google Gemini", needsKey: true, needsUrl: false },
  { id: "groq", label: "Groq", needsKey: true, needsUrl: false },
  { id: "openai", label: "OpenAI", needsKey: true, needsUrl: false },
  { id: "ollama", label: "Ollama (on this computer)", needsKey: false, needsUrl: true },
  { id: "custom", label: "Other OpenAI-compatible service", needsKey: false, needsUrl: true },
] as const;

export type ProviderId = (typeof PROVIDERS)[number]["id"];

export interface ProviderSettings {
  provider: ProviderId;
  apiKey: string;
  model: string;
  baseUrl: string;
  remember: boolean;
}

const STORAGE_KEY = "codemind-provider";
const listeners = new Set<() => void>();
// Kept in memory only, unless the user chooses to remember it on this device.
let current: ProviderSettings | null = null;
let loaded = false;

function load(): ProviderSettings | null {
  if (!loaded && typeof window !== "undefined") {
    loaded = true;
    try {
      const saved = window.localStorage.getItem(STORAGE_KEY);
      if (saved) current = { ...(JSON.parse(saved) as ProviderSettings), remember: true };
    } catch {
      current = null;
    }
  }
  return current;
}

export function saveProvider(settings: ProviderSettings) {
  current = settings;
  try {
    if (settings.remember) window.localStorage.setItem(STORAGE_KEY, JSON.stringify(settings));
    else window.localStorage.removeItem(STORAGE_KEY);
  } catch {
    // Storage may be blocked; the settings still work for this visit.
  }
  listeners.forEach((listener) => listener());
}

export function forgetProvider() {
  current = null;
  try {
    window.localStorage.removeItem(STORAGE_KEY);
  } catch {
    // Nothing stored.
  }
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useProvider(): ProviderSettings | null {
  return useSyncExternalStore(subscribe, load, () => null);
}

export function isConfigured(settings: ProviderSettings | null): settings is ProviderSettings {
  if (!settings || !settings.model) return false;
  const info = PROVIDERS.find((p) => p.id === settings.provider);
  return Boolean(info && (!info.needsKey || settings.apiKey) && (settings.provider !== "custom" || settings.baseUrl));
}

/** Request headers for the backend. The key goes to the backend only, for that request. */
export function providerHeaders(settings: Pick<ProviderSettings, "provider" | "apiKey" | "model" | "baseUrl">): Record<string, string> {
  const headers: Record<string, string> = { "X-LLM-Provider": settings.provider };
  if (settings.apiKey) headers["X-LLM-Key"] = settings.apiKey;
  if (settings.model) headers["X-LLM-Model"] = settings.model;
  if (settings.baseUrl) headers["X-LLM-Base-URL"] = settings.baseUrl;
  return headers;
}

export function maskKey(key: string): string {
  if (!key) return "";
  return key.length <= 8 ? "••••" : `${key.slice(0, 3)}…${key.slice(-4)}`;
}

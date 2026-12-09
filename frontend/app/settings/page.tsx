import type { Metadata } from "next";
import { ProviderSettingsForm } from "@/components/provider-settings";

export const metadata: Metadata = { title: "Settings · CodeMind AI" };

export default function SettingsPage() {
  return (
    <main className="mx-auto max-w-2xl px-4 py-10 md:px-6">
      <h1 className="text-2xl font-semibold tracking-tight">Language model</h1>
      <p className="mt-2 max-w-prose text-muted">
        Chat answers use your own API key. Analysis, the graph, dependencies and search work
        without one.
      </p>
      <ProviderSettingsForm />
    </main>
  );
}

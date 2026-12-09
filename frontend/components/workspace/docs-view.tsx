"use client";

import Link from "next/link";
import { useState } from "react";
import { ErrorState, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { useApi } from "@/hooks/use-api";
import { api, errorMessage, type Documentation } from "@/lib/api";
import { isConfigured, providerHeaders, useProvider } from "@/lib/provider-store";
import { AnswerText } from "./answer-text";
import { useOpenCode } from "./code-panel";

const SELECT = "mt-2 h-9 w-full rounded-control border border-line bg-surface px-2 text-foreground";
const SOURCE_LANGUAGES = new Set(["python", "javascript", "typescript"]);

export function DocsView({ repositoryId, repositoryName }: { repositoryId: string; repositoryName: string }) {
  const provider = useProvider();
  const openCode = useOpenCode();
  const [files] = useApi(`${repositoryId}:doc-files`, (signal) => api.files(repositoryId, signal));
  const [target, setTarget] = useState("readme");
  const [language, setLanguage] = useState<"en" | "fr">("en");
  const [result, setResult] = useState<Documentation | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);

  if (!isConfigured(provider)) {
    return (
      <div className="max-w-3xl py-6">
        <p className="border-l-2 border-interactive py-1 pl-4">
          Documentation is written by your language model.{" "}
          <Link href="/settings" className="text-interactive underline">Configure one in Settings</Link>.
        </p>
      </div>
    );
  }

  async function generate() {
    if (!isConfigured(provider)) return;
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const body = target === "readme" ? { target: "readme" as const, language } : { target: "module" as const, path: target, language };
      setResult(await api.documentation(repositoryId, body, providerHeaders(provider)));
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setBusy(false);
    }
  }

  const fileName = target === "readme" ? "README.md" : `${target.split("/").at(-1)?.replace(/\.\w+$/, "")}.md`;
  const sourceFiles = files.state === "ready" ? files.data.files.filter((f) => SOURCE_LANGUAGES.has(f.language)) : [];

  return (
    <div className="max-w-3xl py-6">
      <div className="grid gap-4 sm:grid-cols-[2fr_1fr]">
        <div>
          <Label htmlFor="doc-target">Document</Label>
          <select id="doc-target" name="doc_target" className={SELECT} value={target} onChange={(e) => setTarget(e.target.value)}>
            <option value="readme">README for {repositoryName}</option>
            {sourceFiles.map((file) => (
              <option key={file.path} value={file.path}>
                Module {file.path}
              </option>
            ))}
          </select>
        </div>
        <div>
          <Label htmlFor="doc-language">Language</Label>
          <select id="doc-language" name="doc_language" className={SELECT} value={language} onChange={(e) => setLanguage(e.target.value as "en" | "fr")}>
            <option value="en">English</option>
            <option value="fr">French</option>
          </select>
        </div>
      </div>
      <Button className="mt-4" onClick={generate} disabled={busy}>
        {busy ? "Writing…" : "Write documentation"}
      </Button>
      {busy ? <Loading label="Your model is writing from the analyzed code. This can take a minute." /> : null}
      {error ? <ErrorState message={error} /> : null}
      {result ? (
        <section aria-label="Generated documentation" className="mt-8">
          <div className="flex flex-wrap gap-2">
            <Button
              variant="outline"
              size="sm"
              onClick={async () => {
                await navigator.clipboard.writeText(result.markdown);
                setCopied(true);
              }}
            >
              {copied ? "Copied" : "Copy Markdown"}
            </Button>
            <Button
              variant="outline"
              size="sm"
              onClick={() => {
                const url = URL.createObjectURL(new Blob([result.markdown], { type: "text/markdown" }));
                const link = Object.assign(document.createElement("a"), { href: url, download: fileName });
                link.click();
                URL.revokeObjectURL(url);
              }}
            >
              Download {fileName}
            </Button>
          </div>
          {!result.verified ? (
            <p className="mt-3 text-sm text-danger">This text could not be linked to any source. Review it before using it.</p>
          ) : null}
          <article className="mt-6 border-t border-line pt-6">
            <AnswerText
              text={result.markdown}
              citations={result.citations}
              onCite={(c) => openCode({ path: c.path, start: c.start_line, end: c.end_line, cited: true })}
            />
          </article>
        </section>
      ) : null}
    </div>
  );
}

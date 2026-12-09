"use client";

import { useRouter } from "next/navigation";
import { useState, useTransition } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { api, errorMessage } from "@/lib/api";

const GITHUB_URL = /^https:\/\/github\.com\/[A-Za-z0-9][A-Za-z0-9-]*\/[A-Za-z0-9._-]+(\/tree\/\S+)?\/?$/;

export function AnalyzeForm() {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);
  const [pending, startTransition] = useTransition();

  function submit(form: FormData) {
    const url = String(form.get("url") ?? "").trim();
    if (!GITHUB_URL.test(url)) {
      setError("Enter an address such as https://github.com/owner/repository.");
      return;
    }
    setError(null);
    startTransition(async () => {
      try {
        const { repository_id } = await api.analyze(url);
        router.push(`/repo/${repository_id}`);
      } catch (cause) {
        setError(errorMessage(cause));
      }
    });
  }

  return (
    <form action={submit} className="mt-6" noValidate>
      <Label htmlFor="url">Repository address</Label>
      <div className="mt-2 flex flex-col gap-2 sm:flex-row">
        <Input
          id="url"
          name="url"
          type="url"
          inputMode="url"
          autoComplete="off"
          spellCheck={false}
          required
          placeholder="https://github.com/pallets/itsdangerous…"
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? "url-error" : "url-hint"}
          className="font-mono"
        />
        <Button type="submit" disabled={pending} className="shrink-0">
          {pending ? "Checking…" : "Analyze repository"}
        </Button>
      </div>
      {error ? (
        <p id="url-error" role="alert" className="mt-2 text-sm text-danger">
          {error}
        </p>
      ) : (
        <p id="url-hint" className="mt-2 text-sm text-muted">
          Public repositories only. To analyze a branch or tag, add /tree/name to the address.
        </p>
      )}
    </form>
  );
}

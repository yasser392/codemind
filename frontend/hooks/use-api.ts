"use client";

import { useCallback, useEffect, useState } from "react";
import { errorMessage } from "@/lib/api";

export type Loadable<T> =
  | { state: "loading" }
  | { state: "error"; message: string }
  | { state: "ready"; data: T };

/** Loads data when `key` changes. Pass null to load nothing. */
export function useApi<T>(
  key: string | null,
  load: (signal: AbortSignal) => Promise<T>,
): [Loadable<T>, () => void] {
  const [result, setResult] = useState<{ key: string | null; value: Loadable<T> }>({
    key: null,
    value: { state: "loading" },
  });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (key === null) return;
    const controller = new AbortController();
    load(controller.signal).then(
      (data) => setResult({ key, value: { state: "ready", data } }),
      (cause) => {
        if (!controller.signal.aborted) setResult({ key, value: { state: "error", message: errorMessage(cause) } });
      },
    );
    return () => controller.abort();
    // `load` is expected to change with `key`.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, attempt]);

  const retry = useCallback(() => {
    setResult((current) => ({ ...current, value: { state: "loading" } }));
    setAttempt((n) => n + 1);
  }, []);

  return [result.key === key ? result.value : { state: "loading" }, retry];
}

"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useCallback, useState } from "react";
import { ErrorState, Loading } from "@/components/states";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useApi } from "@/hooks/use-api";
import { api, type Repository } from "@/lib/api";
import { shortSha } from "@/lib/format";
import { ChatView } from "./chat-view";
import { CodePanelProvider } from "./code-panel";
import { DependenciesView } from "./dependencies-view";
import { DocsView } from "./docs-view";
import { GraphView } from "./graph-view";
import { IssuesView } from "./issues-view";
import { Overview } from "./overview";

const TABS = ["overview", "chat", "graph", "dependencies", "issues", "docs"] as const;
type Tab = (typeof TABS)[number];

function isTab(value: string | null): value is Tab {
  return TABS.includes(value as Tab);
}

export function Workspace({ repositoryId }: { repositoryId: string }) {
  const router = useRouter();
  const params = useSearchParams();
  const tab: Tab = isTab(params.get("tab")) ? (params.get("tab") as Tab) : "overview";
  const [version, setVersion] = useState(0);
  const [repository, retry] = useApi(`${repositoryId}:${version}`, (signal) => api.repository(repositoryId, signal));
  // Keep showing the last loaded data while a refresh is in flight.
  const [current, setCurrent] = useState<Repository | null>(null);
  if (repository.state === "ready" && repository.data !== current) setCurrent(repository.data);

  const navigate = useCallback(
    (next: Partial<Record<"tab" | "node", string | null>>) => {
      const search = new URLSearchParams(params.toString());
      for (const [key, value] of Object.entries(next)) {
        if (value) search.set(key, value);
        else search.delete(key);
      }
      router.push(`?${search.toString()}`, { scroll: false });
    },
    [params, router],
  );

  const refresh = useCallback(() => setVersion((n) => n + 1), []);

  if (!current) {
    if (repository.state === "error") {
      return (
        <main className="px-4 md:px-6">
          <ErrorState message={repository.message} onRetry={retry} />
        </main>
      );
    }
    return (
      <main className="px-4 md:px-6">
        <Loading label="Loading the repository…" />
      </main>
    );
  }

  const ready = current.status === "ready";
  return (
    <CodePanelProvider repositoryId={repositoryId}>
      <main className="flex min-h-[calc(100vh-3rem)] flex-col">
        <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 px-4 pt-5 md:px-6">
          <h1 className="text-xl font-semibold tracking-tight">
            {current.owner}/{current.name}
          </h1>
          <p className="font-mono text-sm text-muted">
            {current.ref}
            {current.commit_sha ? ` at ${shortSha(current.commit_sha)}` : ""}
          </p>
        </div>
        <Tabs
          value={ready ? tab : "overview"}
          onValueChange={(value) => navigate({ tab: value === "overview" ? null : value })}
          className="mt-4 flex flex-1 flex-col gap-0"
        >
          <TabsList className="mx-4 md:mx-6">
            <TabsTrigger value="overview">Overview</TabsTrigger>
            <TabsTrigger value="chat" disabled={!ready}>
              Chat
            </TabsTrigger>
            <TabsTrigger value="graph" disabled={!ready}>
              Graph
            </TabsTrigger>
            <TabsTrigger value="dependencies" disabled={!ready}>
              Dependencies
            </TabsTrigger>
            <TabsTrigger value="issues" disabled={!ready}>
              Issues
            </TabsTrigger>
            <TabsTrigger value="docs" disabled={!ready}>
              Docs
            </TabsTrigger>
          </TabsList>
          <TabsContent value="overview" className="px-4 md:px-6">
            <Overview repository={current} onChanged={refresh} onExplore={(node) => navigate({ tab: "dependencies", node })} />
          </TabsContent>
          {ready ? (
            <>
              <TabsContent value="chat" className="px-4 md:px-6">
                <ChatView repositoryId={repositoryId} />
              </TabsContent>
              <TabsContent value="graph" className="flex min-h-[70vh] flex-1 flex-col">
                <GraphView repositoryId={repositoryId} onExplore={(node) => navigate({ tab: "dependencies", node })} />
              </TabsContent>
              <TabsContent value="dependencies" className="px-4 md:px-6">
                <DependenciesView
                  repositoryId={repositoryId}
                  node={params.get("node")}
                  onSelect={(node) => navigate({ node })}
                />
              </TabsContent>
              <TabsContent value="issues" className="px-4 md:px-6">
                <IssuesView repositoryId={repositoryId} />
              </TabsContent>
              <TabsContent value="docs" className="px-4 md:px-6">
                <DocsView repositoryId={repositoryId} repositoryName={`${current.owner}/${current.name}`} />
              </TabsContent>
            </>
          ) : null}
        </Tabs>
      </main>
    </CodePanelProvider>
  );
}

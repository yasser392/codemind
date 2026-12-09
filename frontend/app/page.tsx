import { AnalyzeForm } from "@/components/analyze-form";
import { RepositoryList } from "@/components/repository-list";

export default function HomePage() {
  return (
    <main className="mx-auto max-w-3xl px-4 py-10 md:px-6">
      <h1 className="text-2xl font-semibold tracking-tight">Analyze a repository</h1>
      <p className="mt-2 max-w-prose text-muted">
        Paste a public GitHub address. CodeMind maps its files, functions and dependencies, so
        you can explore them and see the exact lines behind every answer.
      </p>
      <AnalyzeForm />
      <section aria-labelledby="analyzed" className="mt-12">
        <h2 id="analyzed" className="text-lg font-semibold">
          Analyzed repositories
        </h2>
        <RepositoryList />
      </section>
    </main>
  );
}

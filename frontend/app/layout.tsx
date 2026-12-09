import "@fontsource-variable/jetbrains-mono";
import "@fontsource-variable/schibsted-grotesk";
import "@xyflow/react/dist/style.css";
import type { Metadata } from "next";
import Link from "next/link";
import { ThemeScript } from "@/components/theme-script";
import { ThemeToggle } from "@/components/theme-toggle";
import { TooltipProvider } from "@/components/ui/tooltip";
import "./globals.css";

export const metadata: Metadata = {
  title: "CodeMind AI",
  description: "Ask questions about a GitHub repository and see the lines that answer them.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className="dark" suppressHydrationWarning>
      <body className="min-h-screen antialiased">
        <ThemeScript />
        <a
          href="#content"
          className="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-50 focus:rounded-control focus:bg-surface focus:px-3 focus:py-2"
        >
          Skip to content
        </a>
        <TooltipProvider>
          <header className="flex h-12 items-center gap-6 border-b border-line px-4 md:px-6">
            <Link href="/" className="font-semibold tracking-tight">
              CodeMind
            </Link>
            <nav className="ml-auto flex items-center gap-1">
              <Link href="/settings" className="rounded-control px-3 py-1.5 text-sm hover:bg-surface">
                Settings
              </Link>
              <ThemeToggle />
            </nav>
          </header>
          <div id="content" tabIndex={-1} className="outline-none">
            {children}
          </div>
        </TooltipProvider>
      </body>
    </html>
  );
}

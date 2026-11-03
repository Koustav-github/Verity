"use client";

import { ModelsBrowser } from "@/components/models-browser";
import { useWorkspace } from "@/components/workspace-context";

export default function ModelsPage() {
  const workspace = useWorkspace();

  return (
    <>
      <header className="mb-6 border-b-2 border-ink pb-4">
        <p className="text-xs uppercase tracking-[0.3em] text-brass">Registry</p>
        <h1 className="mt-1 font-mono text-2xl font-bold tracking-tight sm:text-3xl">
          Every version, and the evidence behind it.
        </h1>
        <p className="mt-2 max-w-xl text-sm text-ink-soft">
          Each version keeps the eval run that justified it, how it was served, and
          what its live traffic has looked like since.
        </p>
      </header>
      <ModelsBrowser workspace={workspace.slug} />
    </>
  );
}

"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { ErrorNote, Field, PageShell, SubmitButton } from "@/components/form";
import { Panel } from "@/components/panel";
import { RequireSession } from "@/components/require-session";
import { apiError, postJson } from "@/lib/api";
import { useSession } from "@/lib/session";

function Workspaces() {
  const { workspaces, reload } = useSession();
  const router = useRouter();
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const response = await postJson("/workspaces", { name });
      if (!response.ok) {
        throw await apiError(response, "Couldn't create the workspace.");
      }
      const body: { slug: string } = await response.json();
      await reload();
      router.push(`/w/${body.slug}`);
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  return (
    <PageShell
      eyebrow="Workspaces"
      title="Where your models live."
      description="A workspace holds models and the people working on them. Start one, or open an invite link to join someone else's."
    >
      {workspaces.length > 0 && (
        <Panel title="Your workspaces" className="mb-8">
          <ul className="-mx-2">
            {workspaces.map((workspace) => (
              <li key={workspace.id}>
                <Link
                  href={`/w/${workspace.slug}`}
                  className="flex items-baseline justify-between gap-3 px-2 py-2 hover:bg-paper"
                >
                  <span className="break-words font-medium">{workspace.name}</span>
                  <span className="shrink-0 text-[10px] uppercase tracking-[0.15em] text-ink-soft">
                    {workspace.role}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        </Panel>
      )}

      <form onSubmit={handleCreate} className="space-y-6 font-mono text-sm">
        <Field
          label="New workspace"
          required
          maxLength={100}
          placeholder="Fraud team"
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
        <SubmitButton busy={busy} busyLabel="Creating…">
          Start a workspace
        </SubmitButton>
      </form>
      {error && <ErrorNote>{error}</ErrorNote>}
    </PageShell>
  );
}

export default function WorkspacesPage() {
  return (
    <RequireSession>
      <Workspaces />
    </RequireSession>
  );
}

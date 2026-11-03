"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { ErrorNote, FormLinks, Note, PageShell, SubmitButton } from "@/components/form";
import { apiError, apiFetch, postJson } from "@/lib/api";
import { useSession } from "@/lib/session";

type Preview = { workspace_name: string; invited_by: string };

export default function JoinPage() {
  const { token } = useParams<{ token: string }>();
  const { status, reload } = useSession();
  const router = useRouter();
  const [preview, setPreview] = useState<Preview | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const response = await apiFetch(`/invites/${encodeURIComponent(token)}`);
        if (!response.ok) {
          throw await apiError(response, "This invite link isn't valid.");
        }
        const body: Preview = await response.json();
        if (!cancelled) setPreview(body);
      } catch (err) {
        if (!cancelled) setProblem((err as Error).message);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [token]);

  async function handleJoin(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const response = await postJson(`/invites/${encodeURIComponent(token)}/accept`);
      if (!response.ok) {
        throw await apiError(response, "Couldn't join this workspace.");
      }
      const body: { slug: string } = await response.json();
      await reload();
      router.push(`/w/${body.slug}`);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (problem) {
    return (
      <PageShell eyebrow="Workspace invite" title="This link doesn't work.">
        <ErrorNote>{problem}</ErrorNote>
        <FormLinks>
          <Link href="/">Go to Verity</Link>
        </FormLinks>
      </PageShell>
    );
  }

  if (!preview) {
    return (
      <PageShell eyebrow="Workspace invite" title="Reading your invite…">
        <span />
      </PageShell>
    );
  }

  const here = encodeURIComponent(`/join/${token}`);

  return (
    <PageShell
      eyebrow="Workspace invite"
      title={`Join ${preview.workspace_name}.`}
      description={`${preview.invited_by} invited you to work on the models in this workspace.`}
    >
      {status === "authenticated" && (
        <form onSubmit={handleJoin} className="font-mono text-sm">
          <SubmitButton busy={busy} busyLabel="Joining…">
            Join workspace
          </SubmitButton>
        </form>
      )}
      {status === "anonymous" && (
        <>
          <Note>Create an account or log in to join. You&apos;ll come straight back here.</Note>
          <FormLinks>
            <Link href={`/signup?next=${here}`}>Create an account</Link>
            <Link href={`/login?next=${here}`}>Log in</Link>
          </FormLinks>
        </>
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
    </PageShell>
  );
}

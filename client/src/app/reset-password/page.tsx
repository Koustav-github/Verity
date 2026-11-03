"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { ErrorNote, Field, FormLinks, Note, PageShell, SubmitButton } from "@/components/form";
import { apiError, postJson } from "@/lib/api";

function ResetForm() {
  const token = useSearchParams().get("token");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const response = await postJson("/auth/reset-password", { token, password });
      if (!response.ok) {
        throw await apiError(response, "Couldn't reset your password.");
      }
      setDone(true);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (done) {
    return (
      <PageShell eyebrow="Reset your password" title="Password changed.">
        <Note>Any other sessions on this account have been logged out.</Note>
        <FormLinks>
          <Link href="/login">Log in</Link>
        </FormLinks>
      </PageShell>
    );
  }

  return (
    <PageShell eyebrow="Reset your password" title="Choose a new password.">
      {token ? (
        <form onSubmit={handleSubmit} className="space-y-6 font-mono text-sm">
          <Field
            label="New password"
            type="password"
            required
            minLength={10}
            maxLength={128}
            autoComplete="new-password"
            hint="At least 10 characters."
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
          <SubmitButton busy={busy} busyLabel="Saving…">
            Set new password
          </SubmitButton>
        </form>
      ) : (
        <Note>This link is incomplete. Request a new one.</Note>
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
      <FormLinks>
        <Link href="/forgot-password">Request a new link</Link>
      </FormLinks>
    </PageShell>
  );
}

export default function ResetPasswordPage() {
  return (
    <Suspense>
      <ResetForm />
    </Suspense>
  );
}

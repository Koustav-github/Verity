"use client";

import Link from "next/link";
import { useState } from "react";
import { ErrorNote, Field, FormLinks, Note, PageShell, SubmitButton } from "@/components/form";
import { apiError, postJson } from "@/lib/api";

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [sent, setSent] = useState(false);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const response = await postJson("/auth/forgot-password", { email });
      if (!response.ok) {
        throw await apiError(response, "Couldn't send a reset link.");
      }
      setSent(true);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <PageShell
      eyebrow="Reset your password"
      title="Forgot your password?"
      description="Enter your email and we'll send a link to choose a new one."
    >
      {sent ? (
        <Note>If that email has an account, a reset link is on its way. It lasts one hour.</Note>
      ) : (
        <form onSubmit={handleSubmit} className="space-y-6 font-mono text-sm">
          <Field
            label="Email"
            type="email"
            required
            autoComplete="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
          <SubmitButton busy={busy} busyLabel="Sending…">
            Send reset link
          </SubmitButton>
        </form>
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
      <FormLinks>
        <Link href="/login">Back to log in</Link>
      </FormLinks>
    </PageShell>
  );
}

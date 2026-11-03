"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { ErrorNote, Field, FormLinks, Note, PageShell, SubmitButton } from "@/components/form";
import { apiError, postJson, safeNext } from "@/lib/api";

function SignupForm() {
  const next = safeNext(useSearchParams().get("next"));
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [sent, setSent] = useState(false);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const response = await postJson("/auth/signup", {
        full_name: fullName,
        email,
        password,
        next,
      });
      if (!response.ok) {
        throw await apiError(response, "Couldn't create your account.");
      }
      setSent(true);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function handleResend() {
    setBusy(true);
    setError(null);
    try {
      const response = await postJson("/auth/resend-verification", { email, password, next });
      if (!response.ok) {
        throw await apiError(response, "Couldn't send another email.");
      }
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (sent) {
    return (
      <PageShell
        eyebrow="Almost there"
        title="Check your email."
        description={`We sent a link to ${email}. Open it and enter your password to finish.`}
      >
        <Note>
          Nothing there? Check your spam folder, or{" "}
          <button type="button" onClick={handleResend} disabled={busy} className="underline hover:text-brass">
            send it again
          </button>
          .
        </Note>
        {error && <ErrorNote>{error}</ErrorNote>}
      </PageShell>
    );
  }

  return (
    <PageShell
      eyebrow="Create an account"
      title="Sign up for Verity."
      description="Start a workspace, or join one you've been invited to."
    >
      <form onSubmit={handleSubmit} className="space-y-6 font-mono text-sm">
        <Field
          label="Full name"
          required
          autoComplete="name"
          value={fullName}
          onChange={(e) => setFullName(e.target.value)}
        />
        <Field
          label="Email"
          type="email"
          required
          autoComplete="email"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
        />
        <Field
          label="Password"
          type="password"
          required
          minLength={10}
          maxLength={128}
          autoComplete="new-password"
          hint="At least 10 characters."
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
        <SubmitButton busy={busy} busyLabel="Creating your account…">
          Create account
        </SubmitButton>
      </form>
      {error && <ErrorNote>{error}</ErrorNote>}
      <FormLinks>
        <Link href={next ? `/login?next=${encodeURIComponent(next)}` : "/login"}>
          Already have an account? Log in
        </Link>
      </FormLinks>
    </PageShell>
  );
}

export default function SignupPage() {
  return (
    <Suspense>
      <SignupForm />
    </Suspense>
  );
}

"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { ErrorNote, Field, FormLinks, Note, PageShell, SubmitButton } from "@/components/form";
import { ApiError, apiError, postJson, safeNext } from "@/lib/api";
import { useSession } from "@/lib/session";

function LoginForm() {
  const next = safeNext(useSearchParams().get("next"));
  const router = useRouter();
  const { status, login } = useSession();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [unverified, setUnverified] = useState(false);
  const [resent, setResent] = useState(false);

  useEffect(() => {
    if (status === "authenticated") {
      router.replace(next ?? "/workspaces");
    }
  }, [status, next, router]);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setUnverified(false);
    setResent(false);
    try {
      await login(email, password);
    } catch (err) {
      if (err instanceof ApiError && err.code === "email_not_verified") {
        setUnverified(true);
      } else {
        setError((err as Error).message);
      }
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
      setResent(true);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <PageShell eyebrow="Welcome back" title="Log in to Verity.">
      <form onSubmit={handleSubmit} className="space-y-6 font-mono text-sm">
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
          autoComplete="current-password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
        <SubmitButton busy={busy} busyLabel="Logging in…">
          Log in
        </SubmitButton>
      </form>

      {error && <ErrorNote>{error}</ErrorNote>}
      {unverified && (
        <Note>
          {resent ? (
            "A new link is on its way. Open it and enter this password to finish."
          ) : (
            <>
              Verify your email before logging in.{" "}
              <button type="button" onClick={handleResend} disabled={busy} className="underline hover:text-brass">
                Send a new link
              </button>
            </>
          )}
        </Note>
      )}

      <FormLinks>
        <Link href="/forgot-password">Forgot your password?</Link>
        <Link href={next ? `/signup?next=${encodeURIComponent(next)}` : "/signup"}>
          Create an account
        </Link>
      </FormLinks>
    </PageShell>
  );
}

export default function LoginPage() {
  return (
    <Suspense>
      <LoginForm />
    </Suspense>
  );
}

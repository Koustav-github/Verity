"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { ErrorNote, Field, FormLinks, Note, PageShell, SubmitButton } from "@/components/form";
import { ApiError, apiError, postJson, safeNext } from "@/lib/api";
import { useSession } from "@/lib/session";

function VerifyForm() {
  const params = useSearchParams();
  const token = params.get("token");
  const next = safeNext(params.get("next"));
  const router = useRouter();
  const { login } = useSession();
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [linkDead, setLinkDead] = useState(false);
  const [alreadyVerified, setAlreadyVerified] = useState(false);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const response = await postJson("/auth/verify", { token, password });
      if (!response.ok) {
        throw await apiError(response, "Couldn't verify your email.");
      }
      const body: { already_verified: boolean; email?: string } = await response.json();
      if (body.already_verified || !body.email) {
        setAlreadyVerified(true);
        return;
      }
      // They've just typed the password, so there's no reason to ask for it again.
      await login(body.email, password);
      router.replace(next ?? "/workspaces");
    } catch (err) {
      if (err instanceof ApiError && (err.code === "token_expired" || err.code === "invalid_token")) {
        setLinkDead(true);
      }
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const loginHref = next ? `/login?next=${encodeURIComponent(next)}` : "/login";

  if (!token) {
    return (
      <PageShell eyebrow="Verify your email" title="This link is incomplete.">
        <Note>Open the link from your email again, or log in to request a new one.</Note>
        <FormLinks>
          <Link href={loginHref}>Log in</Link>
        </FormLinks>
      </PageShell>
    );
  }

  if (alreadyVerified) {
    return (
      <PageShell eyebrow="Verify your email" title="Already verified.">
        <Note>This email is verified, so you can log in.</Note>
        <FormLinks>
          <Link href={loginHref}>Log in</Link>
        </FormLinks>
      </PageShell>
    );
  }

  return (
    <PageShell
      eyebrow="Verify your email"
      title="One last step."
      description="Enter the password you chose when you signed up. This proves the link and the account belong to the same person."
    >
      {!linkDead && (
        <form onSubmit={handleSubmit} className="space-y-6 font-mono text-sm">
          <Field
            label="Password"
            type="password"
            required
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
          <SubmitButton busy={busy} busyLabel="Verifying…">
            Verify and continue
          </SubmitButton>
        </form>
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
      <FormLinks>
        <Link href={loginHref}>Log in to request a new link</Link>
        <Link href="/forgot-password">Forgot your password?</Link>
      </FormLinks>
    </PageShell>
  );
}

export default function VerifyPage() {
  return (
    <Suspense>
      <VerifyForm />
    </Suspense>
  );
}

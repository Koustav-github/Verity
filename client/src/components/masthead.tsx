"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useSession } from "@/lib/session";

/** The masthead. Lives in the layout rather than a page so it sits above every view and
 *  stays put when the tab changes. */
export function Masthead() {
  const { status, user, workspaces, logout } = useSession();
  const router = useRouter();
  const { slug } = useParams<{ slug?: string }>();

  async function handleLogout() {
    await logout();
    router.push("/login");
  }

  return (
    <header className="border-b-2 border-ink bg-paper-raised">
      {/* max-w-6xl matches the registry, the widest view beneath it. */}
      <div className="mx-auto flex w-full max-w-6xl flex-wrap items-baseline gap-x-4 gap-y-1 px-4 py-3">
        <Link
          href="/"
          className="font-mono text-2xl font-extrabold uppercase leading-none tracking-[0.28em] sm:text-3xl"
        >
          Verity
        </Link>
        <span className="text-xs uppercase tracking-[0.25em] text-brass">Model registry</span>

        {status === "authenticated" ? (
          <div className="ml-auto flex flex-wrap items-baseline gap-x-3 gap-y-1 font-mono text-xs">
            <label className="flex items-baseline gap-2">
              <span className="sr-only">Workspace</span>
              <select
                value={slug ?? ""}
                onChange={(e) => router.push(e.target.value ? `/w/${e.target.value}` : "/workspaces")}
                className="max-w-48 border-b border-ink bg-transparent py-0.5 outline-none focus-visible:border-brass"
              >
                <option value="">All workspaces</option>
                {workspaces.map((workspace) => (
                  <option key={workspace.id} value={workspace.slug}>
                    {workspace.name}
                  </option>
                ))}
              </select>
            </label>
            <span className="hidden text-ink-soft sm:inline">{user?.full_name}</span>
            <button
              type="button"
              onClick={handleLogout}
              className="uppercase tracking-[0.2em] text-ink-soft hover:text-brass"
            >
              Log out
            </button>
          </div>
        ) : (
          <span className="ml-auto hidden text-xs text-ink-soft sm:block">
            Hawkeye · Nat · Fury · Falcon
          </span>
        )}
      </div>
    </header>
  );
}

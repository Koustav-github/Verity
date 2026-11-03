"use client";

import Link from "next/link";
import { useParams, usePathname } from "next/navigation";
import { createContext, useContext, useEffect, useState } from "react";
import { ApiError, apiError, apiFetch } from "@/lib/api";
import type { WorkspaceSummary } from "@/lib/session";

const WorkspaceContext = createContext<WorkspaceSummary | null>(null);

export function useWorkspace(): WorkspaceSummary {
  const workspace = useContext(WorkspaceContext);
  if (!workspace) {
    throw new Error("useWorkspace must be used inside a workspace page");
  }
  return workspace;
}

export const NO_ACCESS_MESSAGE =
  "You no longer have access to this workspace, or it doesn't exist.";

function Tab({ href, active, children }: { href: string; active: boolean; children: React.ReactNode }) {
  return (
    <Link
      href={href}
      className={`border-2 px-3 py-1 ${active ? "border-ink bg-ink text-paper" : "border-ink text-ink-soft hover:text-ink"}`}
    >
      {children}
    </Link>
  );
}

/** Loads the workspace once for every tab, and shows one clear message if it's out of reach,
 *  whether that's a stale link or someone having just been removed. */
export function WorkspaceFrame({ children }: { children: React.ReactNode }) {
  const { slug } = useParams<{ slug: string }>();
  const pathname = usePathname();
  const [workspace, setWorkspace] = useState<WorkspaceSummary | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const response = await apiFetch(`/workspaces/${encodeURIComponent(slug)}`);
        if (!response.ok) {
          throw response.status === 404
            ? new ApiError(NO_ACCESS_MESSAGE, 404)
            : await apiError(response, "Couldn't open this workspace.");
        }
        const body: WorkspaceSummary = await response.json();
        if (!cancelled) {
          setWorkspace(body);
          setProblem(null);
        }
      } catch (err) {
        if (!cancelled) {
          setWorkspace(null);
          setProblem((err as Error).message);
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [slug]);

  const base = `/w/${slug}`;
  const onModels = pathname === `${base}/models`;
  const onMembers = pathname === `${base}/members`;

  return (
    <div className="flex flex-1 justify-center px-4 py-6 sm:py-8">
      {/* The intake form is a single column of fields and reads best narrow. The registry
          is a list beside a detail pane and was being strangled by the same width. */}
      <main className={`w-full ${onModels ? "max-w-6xl" : "max-w-xl"}`}>
        {problem && (
          <div className="font-mono text-xs">
            <p className="border border-fail px-4 py-3 text-fail" role="alert">
              {problem}
            </p>
            <p className="mt-4">
              <Link href="/workspaces" className="text-ink-soft underline hover:text-brass">
                Back to your workspaces
              </Link>
            </p>
          </div>
        )}
        {!problem && !workspace && (
          <p className="font-mono text-xs text-ink-soft">Opening the workspace…</p>
        )}
        {workspace && (
          <WorkspaceContext.Provider value={workspace}>
            <p className="mb-2 break-words font-mono text-xs uppercase tracking-[0.2em] text-ink-soft">
              {workspace.name}
            </p>
            <nav className="mb-6 flex gap-2 font-mono text-xs uppercase tracking-[0.2em]">
              <Tab href={base} active={!onModels && !onMembers}>
                Upload
              </Tab>
              <Tab href={`${base}/models`} active={onModels}>
                Models
              </Tab>
              <Tab href={`${base}/members`} active={onMembers}>
                Members
              </Tab>
            </nav>
            {children}
          </WorkspaceContext.Provider>
        )}
      </main>
    </div>
  );
}

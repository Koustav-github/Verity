"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect } from "react";
import { useSession } from "@/lib/session";

/** Hides a page until the session is known, and sends anyone without one to log in and back.
 *  This is for the person using the page. The server is what actually enforces access. */
export function RequireSession({ children }: { children: React.ReactNode }) {
  const { status } = useSession();
  const router = useRouter();
  const pathname = usePathname();

  useEffect(() => {
    if (status === "anonymous") {
      router.replace(`/login?next=${encodeURIComponent(pathname)}`);
    }
  }, [status, router, pathname]);

  if (status !== "authenticated") {
    return (
      <p className="px-4 py-10 text-center font-mono text-xs text-ink-soft">
        Checking your session…
      </p>
    );
  }
  return <>{children}</>;
}

"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { ErrorNote, Note, PageHeader, SmallButton } from "@/components/form";
import { Panel } from "@/components/panel";
import { useWorkspace } from "@/components/workspace-context";
import { apiError, apiFetch, postJson } from "@/lib/api";
import { useSession } from "@/lib/session";

type Member = {
  user_id: string;
  email: string;
  full_name: string;
  role: "owner" | "member";
  joined_at: string;
};

type Invite = {
  id: string;
  expires_at: string;
  revoked_at: string | null;
};

function formatDate(value: string) {
  return new Date(value).toLocaleDateString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}

export default function MembersPage() {
  const workspace = useWorkspace();
  const { user, reload } = useSession();
  const router = useRouter();
  const isOwner = workspace.role === "owner";
  const base = `/workspaces/${encodeURIComponent(workspace.slug)}`;

  const [members, setMembers] = useState<Member[] | null>(null);
  const [invites, setInvites] = useState<Invite[]>([]);
  const [newLink, setNewLink] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [now] = useState(() => Date.now());

  const load = useCallback(async () => {
    const response = await apiFetch(`${base}/members`);
    if (!response.ok) {
      throw await apiError(response, "Couldn't read the members.");
    }
    const body: { members: Member[] } = await response.json();
    setMembers(body.members);

    if (isOwner) {
      const invitesResponse = await apiFetch(`${base}/invites`);
      if (!invitesResponse.ok) {
        throw await apiError(invitesResponse, "Couldn't read the invite links.");
      }
      const invitesBody: { invites: Invite[] } = await invitesResponse.json();
      setInvites(invitesBody.invites);
    }
  }, [base, isOwner]);

  useEffect(() => {
    let cancelled = false;
    // Every setState in load() comes after an await, which is what this rule asks for. It just
    // can't see through the call.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    load().catch((err) => {
      if (!cancelled) setError((err as Error).message);
    });
    return () => {
      cancelled = true;
    };
  }, [load]);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await action();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const createInvite = () =>
    run(async () => {
      const response = await postJson(`${base}/invites`);
      if (!response.ok) {
        throw await apiError(response, "Couldn't create an invite link.");
      }
      const body: { url: string } = await response.json();
      setNewLink(body.url);
      setCopied(false);
      await load();
    });

  const revokeInvite = (inviteId: string) =>
    run(async () => {
      const response = await apiFetch(`${base}/invites/${encodeURIComponent(inviteId)}`, {
        method: "DELETE",
      });
      if (!response.ok) {
        throw await apiError(response, "Couldn't revoke this link.");
      }
      await load();
    });

  const removeMember = (member: Member) =>
    run(async () => {
      const leaving = member.user_id === user?.id;
      const question = leaving
        ? `Leave ${workspace.name}?`
        : `Remove ${member.full_name}? This also ends every invite link for this workspace, so anyone still waiting to join will need a new one.`;
      if (!window.confirm(question)) {
        return;
      }
      const response = await apiFetch(`${base}/members/${encodeURIComponent(member.user_id)}`, {
        method: "DELETE",
      });
      if (!response.ok) {
        throw await apiError(response, "Couldn't remove this person.");
      }
      if (leaving) {
        await reload();
        router.push("/workspaces");
        return;
      }
      setNewLink(null);
      setNotice(`${member.full_name} was removed, and all existing invite links were ended.`);
      await load();
    });

  async function copyLink() {
    if (!newLink) return;
    try {
      await navigator.clipboard.writeText(newLink);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  }

  const activeInvites = invites.filter(
    (invite) => !invite.revoked_at && new Date(invite.expires_at).getTime() > now,
  );

  return (
    <>
      <PageHeader
        eyebrow="Members"
        title="Who works here."
        description="Everyone here can upload, evaluate and view this workspace's models. Only the owner can invite people and deploy."
      />

      <Panel title="People">
        {!members && !error && <p className="text-xs text-ink-soft">Reading members…</p>}
        {members && (
          <ul className="divide-y divide-dotted divide-rule">
            {members.map((member) => {
              const isSelf = member.user_id === user?.id;
              const canRemove = member.role !== "owner" && (isOwner || isSelf);
              return (
                <li key={member.user_id} className="flex items-baseline justify-between gap-3 py-2">
                  <span className="min-w-0">
                    <span className="block break-words font-medium">
                      {member.full_name}
                      {isSelf && " (you)"}
                    </span>
                    <span className="block break-all text-xs text-ink-soft">{member.email}</span>
                  </span>
                  <span className="flex shrink-0 items-baseline gap-3">
                    <span className="text-[10px] uppercase tracking-[0.15em] text-ink-soft">
                      {member.role}
                    </span>
                    {canRemove && (
                      <SmallButton disabled={busy} onClick={() => removeMember(member)}>
                        {isSelf ? "Leave" : "Remove"}
                      </SmallButton>
                    )}
                  </span>
                </li>
              );
            })}
          </ul>
        )}
      </Panel>

      {isOwner && (
        <Panel
          title="Invite links"
          className="mt-6"
          action={
            <SmallButton disabled={busy} onClick={createInvite}>
              New link
            </SmallButton>
          }
        >
          <p className="text-xs text-ink-soft">
            Anyone with a link can join, and can then upload models. Only share it with people you
            trust. A link works for several people and lasts 7 days.
          </p>

          {newLink && (
            <div className="mt-3 border border-rule bg-paper px-3 py-2">
              <p className="mb-1 text-[10px] uppercase tracking-[0.15em] text-ink-soft">
                Copy it now. It won&apos;t be shown again.
              </p>
              <p className="break-all text-xs">{newLink}</p>
              <SmallButton className="mt-2" onClick={copyLink}>
                {copied ? "Copied" : "Copy link"}
              </SmallButton>
            </div>
          )}

          {activeInvites.length > 0 && (
            <ul className="mt-3 divide-y divide-dotted divide-rule">
              {activeInvites.map((invite) => (
                <li key={invite.id} className="flex items-baseline justify-between gap-3 py-2">
                  <span className="text-xs">Active until {formatDate(invite.expires_at)}</span>
                  <SmallButton disabled={busy} onClick={() => revokeInvite(invite.id)}>
                    Revoke
                  </SmallButton>
                </li>
              ))}
            </ul>
          )}
        </Panel>
      )}

      {notice && <Note>{notice}</Note>}
      {error && <ErrorNote>{error}</ErrorNote>}
    </>
  );
}

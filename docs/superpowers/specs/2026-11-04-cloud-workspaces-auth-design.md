# Cloud workspaces and authentication

## Context

Verity changes shape here. It has been a single-user local application in which every
route is open and `user_id` is whatever the caller sends. It becomes a server-hosted
product: a person signs up, starts a workspace, brings in other workers with an invite
link, and works on the same models together. Deploying a model becomes the thing people
pay for. The price and payment method are decided later, but the gate has to exist now.

This replaces the README's V1.5 plan. That plan was organizations with one shared API key;
this one is workspaces joined by invite link, with no API keys.

### Settled decisions

| Decision | Choice | Source |
|---|---|---|
| Unit of collaboration | A workspace that a person starts and others join | Product owner |
| Joining | Invite links only. No API keys, shared or personal | Product owner |
| Deploying | Requires payment; gateway integrated later | Product owner |
| Signup | Real, with details stored in Supabase | Product owner |
| Auth | JWT, in FastAPI, with tables migrated by Alembic | Product owner |
| Look | Same flavor as the local application | Product owner |
| Email | Amazon SES on the current AWS account, from `verity.deploy.support@gmail.com` | Product owner |
| Database | New Supabase project `gtdsytvszhdliqktsgmg`, empty | Observed; the old project no longer resolves |

Everything else in this document is the author's call and is listed under "Calls made for
review" at the end.

## Goals

- A person can sign up, verify their email, log in, and reset a forgotten password.
- A person can start a workspace and share an invite link. Anyone with a valid link can
  join once they have a verified account.
- All models, versions, evals, telemetry and alerts belong to a workspace, and only its
  members can reach them.
- No model can be deployed unless its workspace is allowed to deploy, and only the owner
  can trigger a deploy.
- The website and the SDK both work through this authentication.

## Non-goals

- Payment gateway, pricing, plans, invoices.
- Public hosting. Which server, domain and TLS is the follow-up project below.
- Isolating model evaluation. Also the follow-up project, and a launch blocker.
- API keys of any kind, including long-lived credentials for production callers of
  `/predict`. These return with the payment work.
- Google/GitHub login, SSO, multi-factor auth.
- Roles beyond owner and member, ownership transfer, deleting a workspace or an account.
- Quotas and the audit log from the old V1.5 plan.
- A marketing landing page.

## Anti-goals

These would make this a failure even if everything technically worked:

- **Open signup on a public server before evaluation is isolated.** An uploaded pickle runs
  arbitrary code when opened. `orchestrator.py` opens the model and the fixture directly in the
  API process, which holds every credential. `execution/sandbox.py` withholds environment
  variables but shares the machine and disk, so a model could read `server/.env` there too.
  This project must not be deployed publicly on its own, and anyone holding an invite link can
  upload, so links must only go to trusted people until this is fixed.
- **A route that trusts a caller-supplied identity.** After this work `user_id` is never read
  from a form, path or query string.
- **Removing a member leaving them with access.** Membership is read from the database on
  each request, never stored in the token.
- **Seeing whether someone else's model exists.** A non-member gets the same 404 as for a
  model that doesn't exist.

## Prerequisites

These need the product owner and don't block writing code, only running against real
services:

1. `SUPABASE_DB_URL` in `server/.env` still points at the old project. It needs the new
   project's session pooler string (port 5432, real password, URL-encoded).
2. `alembic upgrade head` has not been run on the new project; its tables don't exist yet.
3. In AWS: give the IAM user `Koustav` `ses:SendEmail` and `ses:GetAccount`. The server uses
   that user, through the keys in `server/.env`. `koustavML` is only the Fargate profile.
4. Verify `verity.deploy.support@gmail.com` in SES in `us-east-1`. Set `SES_SENDER` and
   `SES_REGION`.

**Known email limit:** the build stays in the SES sandbox, so email only reaches addresses
verified in SES, and `VERITY_EMAIL_BACKEND=console` covers local work until then. AWS requires
a verified sending domain for production access, which `gmail.com` can't provide, so a domain
of our own is needed before launch. Until then, SES can't sign mail as `gmail.com`, so messages
fail sender authentication. Gmail's DMARC policy is currently `p=none`, so they aren't rejected
on that basis, but they may land in spam. The domain fixes this too, and only changes
`SES_SENDER`.

## Data model

New tables, using the repo's prefixed text ids (`mv_...`) and singular names. All timestamps
are timezone-aware.

| Table | Columns |
|---|---|
| `app_user` (`user` is reserved in Postgres) | `id` (`usr_`), `email` (unique, stored lowercase), `full_name`, `password_hash`, `email_verified_at`, `created_at` |
| `workspace` | `id` (`ws_`), `name`, `slug` (unique, immutable), `owner_id`, `deploy_enabled` (default false), `created_at` |
| `workspace_member` | `workspace_id`, `user_id`, `role` (`owner` or `member`), `joined_at`; primary key on the pair |
| `workspace_invite` | `id` (`inv_`), `workspace_id`, `token_hash` (unique), `created_by`, `expires_at`, `revoked_at`, `created_at` |
| `refresh_token` | `id`, `user_id`, `family_id`, `token_hash` (unique), `expires_at`, `revoked_at`, `created_at` |
| `email_token` | `id`, `user_id`, `purpose` (`verify` or `reset`), `token_hash` (unique), `expires_at`, `used_at`, `created_at` |

Changes to existing tables:

- `model`: `user_id` becomes `workspace_id` (foreign key). `uq_model_user_id_name` becomes
  unique on `(workspace_id, name)`. Add `created_by`.
- `model_version`: `user_id` becomes `workspace_id` (foreign key) plus `uploaded_by`. The
  workspace lives directly on the version because a version can exist before it is linked to
  a model, and every `/model_versions/...` route needs to authorize against it.

The new project is empty, so no data needs backfilling. Write these as one new Alembic
revision on top of the current head, `4d3c31bd85bd`, with a working downgrade.

**Row-level security:** Supabase exposes the `public` schema over its REST API. The same
revision enables RLS, with no policies, on every table in `public`: the new ones and all
existing ones. The server's `sb_secret_` key bypasses RLS, so the application keeps working
while the publishable key can read nothing. A test or check must confirm this against the
real database, because a mistake here publishes password hashes.

## Authentication

**Passwords:** Argon2id, minimum 10 characters.

**Signup:** full name, email, password. Sends a verification link valid for 24 hours. Login
is refused until the email is verified, with a way to resend the link.

**Verification:** the link carries the password and name of the signup that requested it, and only
works for someone who enters that password. An unverified signup proves nothing about who owns an
address, so a link alone can't set anything: otherwise an attacker could register a victim's email
in advance, or request a link with their own password and wait for the victim to open it. Resend
takes a password for the same reason.

**Tokens:**

- Access token: JWT, HS256, 15 minutes, signed with `VERITY_JWT_SECRET`. The server refuses
  to start without that secret. It carries the user id and expiry only.
- Refresh token: random, 30 days, stored hashed, rotated on every use. Reusing a rotated
  token revokes its whole family. Allow a short grace period, because SDK processes and
  browser tabs can legitimately race on the same token.

**Where the client keeps them:**

- Website: access token in memory only; refresh token in an `HttpOnly`, `SameSite=Lax`
  cookie scoped to `/auth`, `Secure` outside local development.
- SDK: `verity login` prompts for email and password and stores both tokens in
  `~/.verity/credentials`, readable only by the user.

**Cookies across origins:** the client keeps calling the API directly, as it does today.
Browser and API must share a site, so local development uses `localhost` for both
(`API_BASE` currently defaults to `127.0.0.1` and must change). CORS origins come from
`VERITY_WEB_ORIGINS` and allow credentials. Hosting must later put both on one registrable
domain.

**Routes:**

| Route | Purpose |
|---|---|
| `POST /auth/signup` | Create the account, send verification |
| `POST /auth/verify` | Consume a verification token |
| `POST /auth/resend-verification` | Send another link |
| `POST /auth/login` | Issue tokens |
| `POST /auth/refresh` | Rotate tokens |
| `POST /auth/logout` | Revoke the refresh token |
| `POST /auth/forgot-password` | Send a reset link, valid for 1 hour |
| `POST /auth/reset-password` | Set a new password and revoke all of the user's refresh tokens |
| `GET /me` | Current user and their workspaces |

Signup, resend and forgot-password respond identically whether or not the email exists. Resend and
forgot-password do their work after responding, so neither timing nor a failed send reveals
anything. Signup reports a failed send, because telling someone to check their inbox when nothing
is coming leaves them stuck, and it attempts a send for known and unknown emails alike.

Rate-limit the unauthenticated auth routes per IP and per email. Login counts only failures, at 10
per email and address, 30 per address and 100 per email in 15 minutes, because a low per-email cap
is a way for a stranger to lock someone out. An in-process limiter is acceptable while the API runs
as one instance.

**Email:** extend the existing SES code in `agents/brain4/falcon/email.py` into something both
Falcon and auth can use. `VERITY_EMAIL_BACKEND=console` logs messages instead of sending them,
for development and tests. It must be set explicitly, so a misconfigured server fails rather
than silently not sending. Links are built from `VERITY_WEB_URL`.

## Workspaces and invites

- Anyone verified can create any number of workspaces and becomes the owner. A person can
  belong to many.
- The slug is generated from the name plus a short random suffix and never changes.
- **Invite links:** the owner creates a link at `/join/<token>`. It is reusable, lasts 7 days,
  and always grants `member`. Only its hash is stored, so the full link is shown once, at
  creation. The owner can revoke links and remove members. A member can leave. The owner can't
  leave.
- **Removing someone ends all of the workspace's links.** A reusable link isn't tied to a person, so
  the removed person could otherwise rejoin, from another account if need be. The owner makes a new
  link for anyone still waiting. Leaving by choice ends nothing.
- **Joining:** a visitor sees the workspace name and who invited them. If logged out, they sign
  up or log in and return to the same link, including through email verification. Accepting
  twice is harmless. Expired or revoked links show a clear message (HTTP 410).

| Route | Who |
|---|---|
| `POST /workspaces`, `GET /workspaces` | Any verified user |
| `GET /workspaces/{slug}`, `GET /workspaces/{slug}/members` | Member |
| `DELETE /workspaces/{slug}/members/{user_id}` | Owner, or the member themselves |
| `POST /workspaces/{slug}/invites`, `GET` the same path, `DELETE .../{invite_id}` | Owner |
| `GET /invites/{token}` | Anyone holding the token |
| `POST /invites/{token}/accept` | Verified user |

## Locking down existing routes

Every route in `server/main.py` gets the authenticated user through a FastAPI dependency, in
the same override-friendly style as `get_metadata_store`.

| Existing route | Change | Who |
|---|---|---|
| `POST /ingest` | `user_id` form field becomes `workspace` (slug) | Member |
| `POST /telemetry` | Every event's version must be in a workspace the caller belongs to; otherwise reject the whole batch | Member |
| `GET /models/{id}/telemetry`, `GET /models/{id}/alerts` | Authorize against the version's workspace | Member |
| `GET /users/{user_id}/models` | Becomes `GET /workspaces/{slug}/models` | Member |
| `GET /models/{model_id}/versions` | Authorize against the model's workspace | Member |
| `GET /model_versions/{id}`, `.../download-urls` | Authorize against the version's workspace | Member |
| `POST /users/{user_id}/models/{name}/predict` | Becomes `POST /workspaces/{slug}/models/{name}/predict` | Member |
| `POST /predictions/{id}/outcomes` | Authorize through prediction → version → workspace | Member |
| `POST /model_versions/{id}/deploy` | Add the deploy gate below | Owner |

Non-members get 404. Thread `workspace_id` through in place of `user_id` in
`SupabaseMetadataStore`, `orchestrator.py`, `registry.py` and Fury.

**Consequence of having no API keys:** `/predict`, `/telemetry` and outcome reports require a
logged-in member's token, so `verity.monitor` uses the credentials file and a customer's
production service has no suitable credential yet. That's acceptable only because nothing is
deployed without being manually enabled. It must be solved in the payment work.

## The deploy gate

Today a promotion deploys automatically inside `/ingest` (`orchestrator.py:133-142`).

- Promotion no longer deploys. It evaluates, registers and promotes as it does now, and
  `/ingest` returns `deployment: null`. The website must show this as "ready to deploy", not as
  a failed deployment.
- `POST /model_versions/{id}/deploy` becomes the only way to deploy. It checks owner, then
  `workspace.deploy_enabled`, and returns HTTP 402 with `{"code": "payment_required"}` if it is
  false.
- `deploy_enabled` has one place in the code that decides it, so the gateway can replace it
  later without touching the route. Until then, it's flipped by hand in the database.
- **Promoting a new version over a deployed one:** the previous container keeps serving.
  `/predict` routes to the model's newest live deployment rather than requiring one on the
  production version. When the owner deploys the new version, the old container is torn down
  only after the new one is healthy, reusing the existing `archived_model_version_id` path in
  `serving/deploy.py`. `redeploy` needs to pass that value through. A retrain must never take a
  paying customer's endpoint down by itself.

## Website

Extend `client/`. It keeps the paper-ledger look: the same tokens in `globals.css`, IBM Plex
Sans and JetBrains Mono, square corners, `Panel` and the existing components. `client/AGENTS.md`
applies: read the Next.js 16 docs in `node_modules/next/dist/docs/` before writing routing or
auth code.

| Page | Contents |
|---|---|
| `/signup`, `/login` | Forms |
| `/verify`, `/forgot-password`, `/reset-password` | Token flows |
| `/join/[token]` | Invite preview and accept |
| `/workspaces` | The user's workspaces; create one |
| `/w/[slug]` | The upload form, moved from `app/page.tsx`, with the "user id" field removed |
| `/w/[slug]/models` | The existing registry |
| `/w/[slug]/members` | Members, and for the owner, invite links |

- `/` redirects to `/login` or the user's workspaces.
- The masthead gains a workspace switcher and an account menu.
- A central fetch wrapper in `lib/verity.ts` attaches the access token and refreshes once on a
  401. Pages hide what the user can't do, but the server is what enforces it.
- The deploy button shows only to owners. When `deploy_enabled` is false it explains that
  deployment requires payment, without naming a price.

## SDK

- Add `verity login` and `verity logout`.
- `--user-id` and `user_id=` become `--workspace` and `workspace=`.
- `upload` and the telemetry reporter attach the token and refresh it automatically.
- A missing or dead session produces an error that says to run `verity login`.
- `assemble` no longer returns a live deployment, and its output must say so.

## Testing and acceptance

Follow the existing pattern: pytest, `TestClient`, dependency overrides, fake stores. New
behavior gets tests for token expiry and tampering, refresh rotation and reuse, verification
and reset tokens being single-use, and invite expiry, revocation and reuse.

A single parametrized test should walk every route in the app and fail if it is reachable
without a token, apart from an explicit public allowlist. A new unprotected route then fails
the build by default.

Done means this works end to end against the real Supabase project and SES:

1. A signs up, verifies by real email, logs in, creates a workspace and copies an invite link.
2. B opens the link logged out, signs up, verifies and lands in the workspace.
3. B uploads a model with the SDK. A sees it in the registry.
4. C, in no workspace, gets 404 on all of it. Removing B cuts B's access immediately.
5. A clicks deploy and gets the payment message. After `deploy_enabled` is set by hand, the same
   click produces a live endpoint that a member can call.
6. The publishable key reads nothing from any table.

Docs to update: `README.md` (the V1.5 section and the "one API key" wording at the top and in
the positioning line), `docs/architecture.md`, `docs/Schemas.md`, `docs/progression.md`,
`server/README.md`.

## Follow-up before public launch

Separate project, required before real users can upload:

1. Run evaluation and introspection in a throwaway container with no credentials and no access
   to the server's disk or network. This includes the direct `cloudpickle.loads` calls in
   `orchestrator.py`, which run in the API process today.
2. Choose hosting on the current AWS account. The API builds Docker images and holds requests
   open for minutes, so it needs a Docker-capable host with long timeouts.
3. Close the public port on Fargate tasks, which is open on `0.0.0.0/0:8000` and bypasses all
   authentication. Only the API should reach containers.
4. Add an upload size limit. `/ingest` reads the whole file into memory.

## Left to the builder

File layout of the new server code, password and JWT libraries, the rate-limiting library, email
wording, the exact refresh grace period, and how the CLI adds subcommands alongside its existing
positional `model_path`.

## Calls made for review

The author's choices, none confirmed by the product owner:

1. Login is refused until the email is verified.
2. Invite links are reusable for 7 days, not single-use or tied to an email address.
3. Only owner and member roles exist; members can upload, evaluate and view, and only the owner
   can deploy and invite.
4. Until the gateway exists, deploying needs a database flag flipped by hand.
5. The old container keeps serving after a new version is promoted, until the owner deploys.
6. `/predict` requires a member's login for now, so production callers wait for the payment work.
7. The local app uses the same login, so only one code path exists.

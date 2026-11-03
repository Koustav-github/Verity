# Cloud Workspaces and Authentication Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Real signup and JWT login, workspaces joined by invite link, every existing route scoped to a workspace, and deploying gated behind a flag the payment gateway will later replace.

**Architecture:** A new `server/accounts/` package holds security primitives, its own Supabase store, and two routers mounted on the existing app. Routes authorize through one `Access` dependency, so tests can swap it out and no route re-implements membership checks. `user_id` is replaced by `workspace_id` throughout the metadata layer, and promotion stops deploying.

**Tech Stack:** FastAPI, Alembic, Supabase (PostgREST client), PyJWT, argon2-cffi, pydantic EmailStr, Next.js 16 / React 19 / Tailwind 4, httpx in the SDK.

**Spec:** `docs/superpowers/specs/2026-11-04-cloud-workspaces-auth-design.md`

## Global Constraints

- Access token: JWT, HS256, 15 minutes, secret `VERITY_JWT_SECRET`; the server refuses to start without it.
- Refresh token: random, 30 days, stored hashed, rotated on use; reuse revokes the family, with a 10-second race grace.
- Verification token 24 hours; reset token 1 hour; invite link 7 days and reusable. All stored hashed.
- Passwords: Argon2id, minimum 10 characters (maximum 128, so hashing can't be used for denial of service).
- Non-members get 404, never 403, on anything inside a workspace.
- `user_id` is never read from a form, path or query string after this work.
- `VERITY_EMAIL_BACKEND=console` must be set explicitly; the default sends through SES.
- Client look is unchanged: tokens in `globals.css`, `Panel`, square corners, no dark mode. Read `client/node_modules/next/dist/docs/` before routing code.
- Follow repo idiom: prefixed text ids, keyword-only store methods, injected fakes in tests, comments explaining why.
- Baseline before this work: server suite 340 passed, 2 skipped.

## Review Focus

- A crafted `next` parameter (`//evil.com`, `https://evil.com`) on login, signup or verify must never redirect off-site. Test in Tasks 3 and 8.
- Clicking a verification link twice shows "already verified, log in", not a scary failure. Test in Task 3.
- `Alice@Example.com` and `alice@example.com` are one account, at signup and at login. Test in Task 3.
- Two browser tabs refreshing at the same moment must not log the user out. Test in Task 3.
- A removed member with a page open sees "you no longer have access", not a blank page or a crash. Task 8 handles it in `apiFetch` callers.

---

### Task 1: Schema and row-level security

**Files:**
- Create: `server/migrations/versions/b7a2e9d41c60_add_accounts_and_workspaces.py`
- Modify: `server/pyproject.toml`, `docs/Schemas.md`

**Interfaces:**
- Produces: tables `app_user`, `workspace`, `workspace_member`, `workspace_invite`, `refresh_token`, `email_token` per the spec's data model; `model.workspace_id`, `model.created_by`, `model_version.workspace_id`, `model_version.uploaded_by`; `model.user_id` and `model_version.user_id` dropped; unique `uq_model_workspace_id_name`.

- [ ] **Step 1:** Add `pyjwt>=2.8`, `argon2-cffi>=23.1`, `email-validator>=2.1` to dependencies. Run `uv sync --extra dev`.
- [ ] **Step 2:** Write the revision with `down_revision = "4d3c31bd85bd"`. Foreign keys use `ondelete="CASCADE"` for membership, invite and token tables. Unique index on `lower(email)` is unnecessary because email is stored lowercase; use a plain unique constraint. Enable RLS with no policies on every table returned by `sa.inspect(bind).get_table_names()`; the downgrade disables it and reverses all column changes.
- [ ] **Step 3:** Run `alembic upgrade head`, then `alembic downgrade -1`, then `alembic upgrade head` against the real project. Expected: all three succeed and `alembic current` shows `b7a2e9d41c60`.
- [ ] **Step 4:** Live check. With `PUBLISHIBLE_KEY`, select from `app_user` and `model` through the Supabase client. Expected: no rows and no column data. With `SUPABASE_KEY`, the same select succeeds. Insert one throwaway `app_user` row first and delete it after, so "no rows" proves RLS, not emptiness.
- [ ] **Step 5:** Update `docs/Schemas.md`. Commit.

### Task 2: Security primitives, email and the account store

**Files:**
- Create: `server/accounts/__init__.py`, `server/accounts/security.py`, `server/accounts/store.py`, `server/email_delivery.py`
- Modify: `server/agents/brain4/falcon/email.py`
- Test: `server/tests/test_accounts_security.py`, `server/tests/test_email_delivery.py`, `server/tests/test_accounts_store.py`, `server/tests/fake_accounts.py`

**Interfaces:**
- Produces, in `accounts/security.py`: `hash_password(password) -> str`; `verify_password(password, stored_hash) -> bool`; `verify_against_dummy(password) -> None` (equalizes login timing for unknown emails); `create_access_token(user_id) -> str`; `decode_access_token(token) -> str` returning the user id, raising `InvalidToken`; `new_opaque_token() -> tuple[str, str]` returning `(raw, sha256_hex)`; `hash_token(raw) -> str`; `require_jwt_secret() -> None`.
- Produces, in `email_delivery.py`: `send_email(*, to, subject, body, client=None)`.
- Produces, in `accounts/store.py`, class `SupabaseAccountStore(client=None)`, keyword-only: `create_user(email, full_name, password_hash) -> dict`, `find_user_by_email(email)`, `find_user(user_id)`, `mark_email_verified(user_id)`, `update_password(user_id, password_hash)`, `save_email_token(user_id, purpose, token_hash, expires_at)`, `find_email_token(token_hash, purpose)`, `consume_email_token(token_id) -> bool` (false if already used), `save_refresh_token(user_id, family_id, token_hash, expires_at)`, `find_refresh_token(token_hash)`, `revoke_refresh_token(token_id)`, `revoke_refresh_family(family_id)`, `revoke_all_refresh_tokens(user_id)`, `create_workspace(name, slug, owner_id) -> dict`, `find_workspace_by_slug(slug)`, `find_workspace(workspace_id)`, `list_workspaces_for_user(user_id) -> list[dict]` (each with `role`), `find_membership(workspace_id, user_id)`, `add_member(workspace_id, user_id, role)` (idempotent upsert), `remove_member(workspace_id, user_id)`, `list_members(workspace_id) -> list[dict]` (each with `email`, `full_name`, `role`, `joined_at`), `create_invite(workspace_id, token_hash, created_by, expires_at) -> dict`, `find_invite_by_hash(token_hash)`, `list_invites(workspace_id)`, `revoke_invite(invite_id, workspace_id) -> bool`.
- Produces, in `tests/fake_accounts.py`: `FakeAccountStore`, an in-memory implementation of every method above, for route tests.

- [ ] **Step 1: Write failing tests.** `test_passwords_round_trip_and_reject_wrong`, `test_access_token_round_trip`, `test_expired_token_rejected` (mint with a past `exp`), `test_token_signed_with_another_secret_rejected`, `test_token_with_alg_none_rejected`, `test_require_jwt_secret_rejects_missing_and_under_32_chars`, `test_new_opaque_token_stores_only_the_hash`. For email: `test_console_backend_logs_and_does_not_touch_ses`, `test_ses_backend_uses_ses_sender`, `test_ses_backend_without_sender_raises`, `test_alert_email_still_goes_through_send_email`. For the store, reuse `FakeTable` from `test_supabase.py` (move it to `tests/fake_supabase.py`): `test_create_user_lowercases_email`, `test_consume_email_token_returns_false_when_already_used`, `test_add_member_is_an_upsert`, `test_revoke_invite_is_scoped_to_its_workspace`.
- [ ] **Step 2:** Run them. Expected: FAIL with import errors.
- [ ] **Step 3: Implement.** PyJWT with `algorithms=["HS256"]` pinned, `iss="verity"`, and `require=["exp","sub","iss"]`. `consume_email_token` updates `.is_("used_at", "null")` and checks returned rows, so concurrent clicks can't both win. `send_email` raises `KeyError` naturally on a missing `SES_SENDER`; Falcon's existing best-effort wrapper in `notify.py` already swallows that.
- [ ] **Step 4:** Run tests. Expected: PASS, and the full suite still at baseline.
- [ ] **Step 5:** Commit.

### Task 3: Auth routes

**Files:**
- Create: `server/accounts/deps.py`, `server/accounts/ratelimit.py`, `server/accounts/routes.py`
- Modify: `server/main.py` (mount router, lifespan calls `require_jwt_secret`, CORS from `VERITY_WEB_ORIGINS` with `allow_credentials=True`, defaulting to `http://localhost:3000`)
- Test: `server/tests/test_auth_routes.py`

**Interfaces:**
- Consumes: Task 2.
- Produces, in `accounts/deps.py`: `get_account_store()` (lru_cached), `get_rate_limiter()` (lru_cached), `get_mailer()`, `get_current_user(authorization header, accounts) -> dict` raising 401 for a missing, invalid, expired or deleted-user token.
- Produces routes per the spec's auth table. `POST /auth/login` and `/auth/refresh` return `{"access_token", "token_type": "bearer", "expires_in": 900, "user": {...}}`. A request body with `"client": "sdk"` also returns `"refresh_token"` in JSON and sets no cookie; otherwise the token is set as cookie `verity_refresh` (`HttpOnly`, `SameSite=Lax`, `Path=/auth`, `Secure` unless `VERITY_COOKIE_SECURE=false`). `/auth/refresh` and `/auth/logout` accept the cookie or a body `refresh_token`.
- Login errors: 401 `{"code": "invalid_credentials"}`; 403 `{"code": "email_not_verified"}` only after a correct password. Rate limited: 429.

- [ ] **Step 1: Write failing tests**, using `FakeAccountStore` and a recording mailer: signup creates a user and mails a link; `test_signup_with_existing_email_returns_the_same_response`; `test_email_case_is_one_account`; `test_short_password_rejected`; login before verifying gives 403 with the code; wrong password and unknown email give an identical 401; `test_verify_is_single_use` where a second call on an already-verified user returns 200 `{"already_verified": true}`; `test_verify_expired_token_rejected`; refresh rotates and the old token stops working; `test_reused_refresh_token_revokes_family`; `test_concurrent_refresh_within_grace_does_not_revoke`; logout revokes; forgot-password response is identical for unknown emails; reset sets the password, is single-use, and revokes all refresh tokens; `test_next_parameter_rejects_off_site_targets` for `//evil.com`, `https://evil.com`, `\\evil.com`, and accepts `/join/abc`; `test_login_is_rate_limited_per_email`; `test_get_me_requires_a_token`; `test_server_refuses_to_start_without_secret` via `with TestClient(app)`.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3: Implement.** `signup` and `resend` take an optional `next` validated by `safe_next(value) -> str | None`, which only accepts a path starting with a single `/` and containing no backslash; it's appended to the emailed link. Links are built from `VERITY_WEB_URL`. Limiter is a small in-process sliding window: 30 per 15 minutes per IP and 10 per 15 minutes per email on signup, login, resend, forgot and reset.
- [ ] **Step 4:** Run tests. Expected: PASS.
- [ ] **Step 5:** Commit.

### Task 4: Workspaces, invites and the Access dependency

**Files:**
- Create: `server/accounts/workspace_routes.py`, `server/accounts/access.py`, `server/accounts/entitlements.py`
- Test: `server/tests/test_workspace_routes.py`, `server/tests/test_access.py`

**Interfaces:**
- Consumes: Tasks 2 and 3.
- Produces, in `accounts/access.py`: class `Access(user, accounts, metadata_store)`, with `.user`; `.workspace(slug) -> dict` (row plus `role`; 404 for non-members and unknown slugs alike); `.owned_workspace(slug) -> dict` (403 for a member); `.workspace_by_id(workspace_id) -> dict`; `.version(model_version_id) -> dict`; `.model(model_id) -> dict`; dependency `get_access(...) -> Access`.
- Produces, in `accounts/entitlements.py`: `can_deploy(workspace) -> bool`. The single place the payment gateway replaces.
- Produces routes per the spec's workspace table. `POST .../invites` returns `{"id", "url", "token", "expires_at"}`; `GET` never returns the token. `GET /invites/{token}` returns `{"workspace_name", "invited_by"}`, with 410 for expired or revoked and 404 for unknown. `POST /invites/{token}/accept` returns `{"slug"}`.

- [ ] **Step 1: Write failing tests:** creating a workspace makes the caller owner; slug comes from the name with a random suffix and survives a non-ASCII name; `/workspaces` lists only the caller's; a non-member gets 404 on workspace and members; a member gets 403 on creating an invite and on removing someone else; a member can leave; the owner can't leave or be removed (409); `test_invite_token_is_stored_hashed_and_shown_once`; expired and revoked links give 410; accepting twice leaves one membership and the role unchanged; `test_owner_accepting_own_link_stays_owner`; invite of another workspace can't be revoked through this workspace's path; removed member's next request gets 404; `Access` tests for version and model of a foreign workspace giving 404.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement. `create_workspace` inserts the workspace then the owner membership; if the second insert fails, delete the workspace, because a workspace with no owner row is unreachable.
- [ ] **Step 4:** Run tests. Expected: PASS.
- [ ] **Step 5:** Commit.

### Task 5: Scope the metadata layer and lock down existing routes

**Files:**
- Modify: `server/main.py`, `server/storage/models/supabase.py`, `server/orchestrator.py`, `server/registry.py`, `server/agents/brain3/fury/registry.py`
- Test: `server/tests/test_main.py`, `test_proxy.py`, `test_orchestrator.py`, `test_fury_registry.py`, `test_registry.py`, `test_supabase.py`, `server/tests/conftest.py`, create `server/tests/test_route_auth.py`

**Interfaces:**
- Consumes: `Access`, `get_access`.
- Produces: store methods take `workspace_id` in place of `user_id`: `find_model(workspace_id, name)`, `create_model(workspace_id, created_by, name, model_class, task_type, alert_email=None)`, `save_model_version(sha256, artifact_uri, workspace_id, uploaded_by, args, status)`, `find_production_version_by_name(workspace_id, name)`, `find_models_by_workspace(workspace_id)`. New `find_model_by_id(model_id)`. `build_artifact(..., workspace_id, uploaded_by, ...)`. `register(workspace_id, created_by, ...)`. `find_existing(workspace_id, ...)`. `registry.list_models(workspace_id, metadata_store)`.
- Produces, in `tests/conftest.py`: fixture `as_member`, overriding `get_access` with an allow-all fake so route behavior tests stay focused, used through `pytestmark`.

- [ ] **Step 1: Write the failing guard test** in `test_route_auth.py`: `test_every_route_requires_a_token_except_the_allowlist` walks `app.routes`, calls each with placeholder path values and no token, and asserts 401. Allowlist is exactly: signup, verify, resend-verification, login, refresh, logout, forgot-password, reset-password, `GET /invites/{token}`, and FastAPI's own docs routes. Also `test_no_route_accepts_user_id_as_input`, inspecting each route's dependant params for the name `user_id`, excluding the member-removal path parameter.
- [ ] **Step 2:** Run. Expected: FAIL, naming the unprotected routes.
- [ ] **Step 3:** Rename through the store, orchestrator, Fury and registry. Update `main.py` per the spec's route table, each route taking `access=Depends(get_access)`. `/telemetry` checks `access.version` for each distinct id before saving anything. `/predictions/{id}/outcomes` checks `access.version(event["model_version_id"])`. `/ingest` passes `workspace_id=access.workspace(slug)["id"]`, `uploaded_by=access.user["id"]`.
- [ ] **Step 4:** Update the listed tests for the renames and add `pytestmark` `as_member`. Keep each test's assertions; only names and URLs change.
- [ ] **Step 5:** Run the full server suite. Expected: all pass, skips unchanged.
- [ ] **Step 6:** Commit.

### Task 6: The deploy gate

**Files:**
- Modify: `server/orchestrator.py`, `server/main.py`, `server/storage/models/supabase.py`
- Test: `server/tests/test_orchestrator.py`, `test_main.py`, `test_proxy.py`, `test_supabase.py`

**Interfaces:**
- Produces: `SupabaseMetadataStore.find_live_deployment_for_model(*, model_id) -> dict | None`, newest live deployment across the model's versions. `build_artifact` no longer accepts `deploy_fn`; the response keeps `deployment: None`.

- [ ] **Step 1: Write failing tests.** `test_promotion_does_not_deploy`; deploy by a member gives 403; `test_deploy_without_entitlement_returns_402_payment_required`; deploy when enabled calls `redeploy`; `test_deploying_a_new_version_tears_down_the_previous_versions_container` (route passes `archived_model_version_id` when the serving deployment belongs to another version); `test_predict_serves_the_previous_container_after_a_new_promotion`, asserting telemetry is recorded against the serving version; predict with no live deployment anywhere still gives the "promoted but not deployed" 404.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Remove `_deploy`, `_default_deploy` and `deploy_fn` from the orchestrator, and delete the five orchestrator deploy tests they make meaningless. Gate the route with `access.owned_workspace` then `can_deploy`. `/predict` resolves through `find_model` then `find_live_deployment_for_model`, using the deployment's `model_version_id` for telemetry.
- [ ] **Step 4:** Run the full server suite. Expected: all pass.
- [ ] **Step 5:** Commit.

### Task 7: SDK login

**Files:**
- Create: `verity/src/verity/auth.py`
- Modify: `verity/src/verity/cli.py`, `client.py`, `transport.py`, `monitor.py`, `verity/pyproject.toml`
- Test: `verity/tests/test_auth.py`, and the existing `test_cli.py`, `test_client.py`, `test_transport.py`, `test_transport_timeout.py`, `test_monitor_reporter.py`

**Interfaces:**
- Produces, in `verity/auth.py`: `login(*, email, password, endpoint, client=None, path=None) -> dict`; `logout(*, endpoint, client=None, path=None)`; `SessionAuth(endpoint, path=None)`, an `httpx.Auth` attaching the bearer token and refreshing once on 401; `NotLoggedIn(Exception)` whose message says to run `verity login`. Credentials live at `~/.verity/credentials`, JSON keyed by endpoint, created with mode 0600.
- Produces: `assemble(model, workspace, name, ...)`; `upload(..., workspace, ..., auth=None)`; CLI `verity login [--endpoint]`, `verity logout [--endpoint]`, and `verity <model_path> --workspace --name`. Replaces `--user-id` everywhere.

- [ ] **Step 1: Write failing tests:** login stores tokens and the file holds nothing but what the server returned; `test_session_auth_refreshes_once_on_401_and_retries`; `test_session_auth_raises_not_logged_in_when_refresh_fails`; `test_missing_credentials_raises_not_logged_in`; tokens for one endpoint aren't sent to another; `test_cli_login_prompts_without_echo`; `test_cli_still_accepts_a_positional_model_path`; `test_user_id_flag_is_gone`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement. The CLI checks `argv[0]` for `login` or `logout` before building the existing parser, so the positional `model_path` keeps working. `assemble`'s printed result notes that nothing was deployed and deploying is done from the workspace. `monitor()` uses `SessionAuth` by default in `_HttpTransport`.
- [ ] **Step 4:** Run `verity` tests. Expected: all pass.
- [ ] **Step 5:** Commit.

### Task 8: Website

**Files:**
- Create: `client/src/lib/session.tsx`, `client/src/lib/api.ts`, `client/src/components/auth-form.tsx`, `client/src/components/masthead.tsx`, `client/src/components/upload-form.tsx`, `client/src/components/deploy-panel.tsx`, `client/src/components/require-session.tsx`, and pages under `client/src/app/`: `signup/page.tsx`, `login/page.tsx`, `verify/page.tsx`, `forgot-password/page.tsx`, `reset-password/page.tsx`, `join/[token]/page.tsx`, `workspaces/page.tsx`, `w/[slug]/page.tsx`, `w/[slug]/members/page.tsx`
- Modify: `client/src/app/page.tsx` (becomes a redirect), `client/src/app/layout.tsx`, `client/src/lib/verity.ts`, `client/src/components/models-browser.tsx`, `model-list.tsx`, `version-detail.tsx`, `deployment-card.tsx`, `evidence-report.tsx`

**Interfaces:**
- Consumes: routes from Tasks 3 to 6.
- Produces, in `lib/api.ts`: `apiFetch(path, init) -> Promise<Response>`, which sends `credentials: "include"`, attaches the in-memory access token, and on 401 runs one single-flight refresh then retries; `setAccessToken`; `API_BASE`, defaulting to `http://localhost:8000`.
- Produces, in `lib/session.tsx`: `SessionProvider` and `useSession() -> {user, workspaces, status, login, logout, refresh}`, restoring the session on load through `/auth/refresh`.
- `safeNext(value)` mirrors the server's rule.

- [ ] **Step 1:** Read `node_modules/next/dist/docs/01-app/` on layouts and pages, linking, and `useSearchParams`/Suspense.
- [ ] **Step 2:** Build `api.ts`, `session.tsx`, `require-session.tsx`, and move every `fetch` in `verity.ts` to `apiFetch`. Change `ingest`, `fetchModels` and `ModelList` from `userId` to a workspace slug.
- [ ] **Step 3:** Build the account pages, then workspace pages, then join. A 404 inside `/w/[slug]` shows "You no longer have access to this workspace, or it doesn't exist", with a link to `/workspaces`.
- [ ] **Step 4:** Move the upload form out of `page.tsx` without the "Your ID" field. Add `deploy-panel.tsx`: a production version with no live deployment shows "Ready to deploy"; owners get the button; a member sees that only the owner can deploy; a 402 or `deploy_enabled=false` explains that deployment requires payment, with no price. Update `deployment-card.tsx` copy and the predict path.
- [ ] **Step 5:** Run `bun run lint` and `bun run build`. Expected: both succeed.
- [ ] **Step 6:** Run server and client locally and use the flows in a browser, or with `curl` plus page fetches where no browser is available. Commit.

### Task 9: End to end and docs

**Files:**
- Create: `server/.env.example`
- Modify: `README.md`, `docs/architecture.md`, `docs/progression.md`, `docs/Schemas.md`, `server/README.md`, `client/README.md`

- [ ] **Step 1:** Add `.env.example` listing every variable, no values. Add local config to `server/.env`: a generated `VERITY_JWT_SECRET`, `VERITY_EMAIL_BACKEND=console`, `VERITY_COOKIE_SECURE=false`, `VERITY_WEB_URL`, `VERITY_WEB_ORIGINS`.
- [ ] **Step 2:** Run the spec's acceptance steps 1 to 6 against real Supabase with the console email backend. Real SES delivery waits on the AWS setup and is reported as not verified if still pending. Delete the test users and workspaces afterward.
- [ ] **Step 3:** Update the docs named in the spec, including replacing the README's "one API key" wording.
- [ ] **Step 4:** Run the full server suite, the `verity` suite, and `bun run lint && bun run build`. Commit.

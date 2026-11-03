# Verity server

The FastAPI app and the agent orchestrator. Everything that runs on Verity's side of the wire
lives here; `agents/` (one directory up) holds the agent logic itself, imported at runtime via a
`sys.path` insert in [`main.py`](main.py).

## Layout

| Path | What it is |
|---|---|
| `main.py` | the app — model routes, CORS, dependency wiring |
| `accounts/` | signup, login, workspaces, invite links, and the access check every route uses |
| `orchestrator.py` | `build_artifact()` — sequences Hawkeye → Nat → Fury → Falcon |
| `telemetry.py` | `summarize()` — pure function over telemetry rows, no I/O |
| `storage/models/` | `S3BlobStore` (artifacts), `SupabaseMetadataStore` (rows) |
| `execution/` | `sandbox.py` (parent) and `runner.py` (child) — where untrusted `predict()` runs |
| `migrations/` | Alembic revisions, hand-written (`target_metadata` is `None` by design) |
| `tests/` | hand-written fakes, no `unittest.mock` anywhere |

## Routes

| Route | Purpose |
|---|---|
| `POST /ingest` | the whole pipeline — artifact in, registered and monitored version out |
| `POST /telemetry` | batched live traffic from `verity.monitor()` |
| `GET /models/{model_version_id}/telemetry` | summarised request count, error rate, percentiles |
| `POST /model_versions/{id}/deploy` | owner only; 402 until the workspace may deploy |
| `POST /workspaces/{slug}/models/{name}/predict` | calls the model, needs a member's login |
| `/auth/*`, `/me` | signup, verification, login, refresh, logout, password reset |
| `/workspaces/*`, `/invites/*` | workspaces, members, invite links |

Every route requires a login except the auth routes and the invite preview.
`tests/test_route_auth.py` fails when one doesn't.

## Configuration

`main.py` loads `server/.env`. Required:

```
SUPABASE_URL=
SUPABASE_KEY=
S3_BUCKET=
S3_REGION=                # bare region id, e.g. us-east-1 — not the console's display name
VERITY_LLM_API_KEY=       # shared by every agent
SUPABASE_DB_URL=          # session pooler, port 5432, for Alembic
VERITY_JWT_SECRET=        # 32+ characters; the server refuses to start without it
VERITY_WEB_URL=           # where links in emails point
VERITY_WEB_ORIGINS=       # comma-separated sites allowed to call the API with cookies
SES_SENDER=               # not needed with VERITY_EMAIL_BACKEND=console
SES_REGION=
```

`SUPABASE_KEY` must be the secret key, because every table has row-level security on. For local
work, set `VERITY_EMAIL_BACKEND=console` to print emails to the terminal and
`VERITY_COOKIE_SECURE=false` to allow the session cookie over http. `.env.example` lists them all.

Optional: `VERITY_LLM_BASE_URL` (defaults to Groq), `S3_ENDPOINT_URL` (point at R2/MinIO
without touching code), and `HAWKEYE_LLM_MODEL` / `NAT_LLM_MODEL` to move one agent to a
different model without moving the others.

AWS credentials come from boto3's standard chain — env vars, shared config, or an instance
role. There is deliberately no fallback default: junk credentials fail in confusing ways,
whereas boto3's missing-credentials error names the problem.

## Running

```powershell
uv sync
uv run alembic upgrade head
uv run uvicorn main:app --reload --port 8000
```

## Tests

```powershell
uv run pytest -q
```

`pyproject.toml` sets `pythonpath = [".", ".."]` so tests import both `server/` modules and
`agents/`. Everything runs offline: no test reaches S3, Supabase, or an LLM.

`tests/test_sandbox.py` is the exception worth knowing about — it spawns a real subprocess with
a real estimator, and asserts that the child *cannot* read `SUPABASE_KEY`. It is a security
claim, so it is tested against the real mechanism rather than a fake.

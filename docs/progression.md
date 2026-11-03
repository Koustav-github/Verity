the record is being maintained after the reboot

1. verity sdk is working, serializes models and push it to the ingestion pipeline on server. The ingestion pipeline hands over the model to orchestrator to build artifacts. Nothing automated
2. Serializes and uploads model at staging and gets artifacts and stores model withOUT any extension. straight what is returned from the llm returns. and the orchestration is set up till this
3. Nat (agent 2, evaluation) is in. The Hawkeye -> Nat handoff is automatic now: one
   `/ingest` call identifies the model AND evaluates it, and `model_version.status`
   moves off `pending` on its own -> `staging` on a pass, `staging_failed` otherwise.
   Ships with the SDK, so `assemble(model, X_test=..., y_test=...)` is the whole loop.
   - The eval mechanism is chosen from the fixture's `kind`, not hardcoded. Only
     `labeled_holdout` is registered; images/RAG/rollout are a module + a registry line
     later, not a rewrite (server/agents/brain2/nat/registry.py).
   - `predict()` runs in a subprocess with every credential withheld
     (server/execution/sandbox.py). There is a test that proves the child cannot read
     SUPABASE_KEY.
   - Systemic metrics (latency percentiles, throughput, memory, CPU, GPU) are measured
     by that harness on every run and gate exactly like quality metrics. Verified: a
     model scoring accuracy 1.0 still fails on a latency threshold.
   - Caveat, deliberately: those numbers are single-process, single-client, cold
     sandbox. Feasibility, not production p99. Real load is Falcon's.

4. shifted the workflow to aws service. There were several challenges with seaweedfs, first i had to get a virtual machine, for hosting seaweedfs distributed storage or else there was no possible way. got the free aws account with $100 free credits, so spun up a s3 bucket, we could have also done a ec2 instance, but utilizing better infra since available.

5. Fury (agent 3, registry) is in. The Hawkeye -> Nat -> Fury handoff is automatic now —
   one `/ingest` call identifies, evaluates, AND registers. This changes what entry 3 said:
   a passing verdict no longer stops at `staging` — it goes straight to `production`, since
   Fury is what actually decides promotion now, not the eval step itself. `staging` is
   effectively retired as a resting state; `staging_failed` and `pending` are unaffected.
   - `name` is now required on every upload (`assemble(model, name=..., ...)`), and it's
     the only thing that decides "is this a new model or a new version of one I already
     know." Uploads grouped under the same name share one `model` row and one lineage.
   - Exact byte-for-byte re-uploads under the same name are a true no-op — checked before
     anything else runs, so a repeat costs nothing (no Hawkeye call, no Nat call, no
     sandbox execution). Verified live: re-uploading an identical model returned the
     existing record with `deduplicated: true`, no new row.
   - Promotion is fully automatic on a passing verdict, with no comparison against the
     incumbent — a new version that clears its own thresholds replaces whatever's
     currently `production`, and the one it replaces moves to `archived`. Both keep their
     own `promoted_from` pointer to the eval_run that justified them, so the archived
     version's evidence isn't lost. Verified live end-to-end against real S3/Supabase/Groq:
     first version of a new model -> production; a second version -> production, first ->
     archived; the same second version re-uploaded -> deduped, no new row.
   - Accepted, undecided risk, not solved here: a version that barely clears its own bar
     can replace an incumbent that was scoring far better, since nothing compares them.
     Mitigated only by visibility (both eval_runs stay on record), not prevented.
   - Fixed along the way, not code: a real repo-hygiene bug where `verity/tests` was
     gitignored, so every prior commit touching SDK tests had silently no-op'd across this
     whole project — the suite existed on disk but was never actually in git history until
     this was caught and fixed.
   Still not automated past here: api-fication (nothing actually serves a `production`
   model yet), Falcon, the `agent_run` audit trail, comparative promotion gating.

6. `client/` is no longer an untouched scaffold — added an MVP intake form (single page,
   `client/src/app/page.tsx`) that calls `/ingest` directly from the browser and renders
   the real response: manifest, per-threshold pass/fail, a verdict stamp. Ships a bundled
   demo model+fixture (`client/public/demo/`) so the whole Hawkeye->Nat->Fury loop is one
   click, no Python needed to try it.
   - The server had no CORS config at all — added it, scoped to localhost:3000, since a
     browser can't call a cross-origin API without it.
   - Client-side SHA-256 (Web Crypto) computes the same digest the server now verifies
     (the fix-wave's finding #3) — the frontend can't get away with a stale/wrong hash
     any more than the CLI can.
   - Fixed a second gitignore-too-broad bug, same category as `verity/tests`: the root
     `.gitignore`'s bare `demo/` pattern was also silently matching `client/public/demo/`
     — scoped it to `/demo/` (root only).
   - Verified against the real backend, not just a build check: a Node script replicating
     the exact browser flow confirmed all three response shapes the UI renders — pass to
     production, an archived-replacement, and a deduplicated repeat.
   Still frontend-only for identify+evaluate+register; there's no view of a model once
   registered (no GET endpoint exists server-side yet), so this only ever shows the result
   of the upload just made, not a history/dashboard.

7. Falcon (agent 4, observability) is in — the V1 loop's four agents are all built. A
   promotion to `production` now switches monitoring on by itself, and the SDK reports live
   traffic back from wherever the customer serves the model.
   - Falcon needs no LLM. Everything it does is deterministic: when Fury promotes a version,
     `promoted_from` already points at the eval_run that justified it, and that row already
     holds measured latency percentiles, throughput, memory and quality scores. The baseline
     is lifted from evidence that already exists rather than guessed.
   - **The honesty constraint that shaped the whole design:** those eval numbers come from a
     single-process, single-client, cold sandbox. Production latency under real concurrency
     will be materially higher. So the config records them tagged `"basis":
     "sandbox_feasibility"` for context and for V7's rule engine — and V1 compares nothing
     and alerts on nothing. A baseline that's wrong by construction would just train people
     to ignore it. New `monitoring_config` table (Schemas.md never specced one, only the
     README diagram named it).
   - `verity.monitor(model, model_version_id=...)` wraps the customer's model; `.predict()`
     behaves identically and telemetry ships from a background thread. The governing rule is
     that telemetry can never be why inference fails or slows: enqueue is non-blocking and
     drops on a full queue, the HTTP call never touches the predict path, and if the model
     raises, the caller gets that exact exception back — recorded, then re-raised unchanged.
   - `GET /models/{id}/telemetry` and a panel in the intake UI make it visible, so this isn't
     write-only. `inputs`/`prediction` columns exist but stay null at V1 — they're for V7
     drift detection, and leaving them empty removes the whole sampling question.
   - Found and fixed during review, not shipped: a background security review caught that
     `status` was an unconstrained string (anything != "ok" counts as an error, so a client
     sending "OK" would silently inflate the error rate) and that the batch size was
     unbounded; and the SDK reporter leaked a thread + atexit reference per instance, could
     stall shutdown for minutes against a dead endpoint, and had a racy drop counter.
   - Declined deliberately: `/telemetry` has no auth. Real, but systemic — the whole app has
     none by design until V1.5, and `/ingest` is equally open while accepting arbitrary
     pickles. Securing one endpoint while that stands would be theatre.
   Still not automated past here: api-fication (nothing serves a `production` model yet —
   Verity will, once built; until then the customer serves it and the SDK reports back),
   alerting and drift (V7), the `agent_run` audit trail, comparative promotion gating.
8. Housekeeping, one real outage fix, and the api-fication decision. Nothing new shipped in the
   pipeline — this entry exists so the next reader isn't confused by three things that changed
   underneath them.
   - **Groq retired the entire Llama line.** `llama-3.3-70b-versatile` started returning 404
     `model_not_found`, which broke both LLM agents at once. `GET /openai/v1/models` on the live
     key showed what was actually reachable; `server/agents/provider.py` now defaults to
     `openai/gpt-oss-120b`. Two tests had pinned the old model as a bare string literal and
     failed for the wrong reason — they now assert against `DEFAULT_MODEL` imported from
     `agents.provider`, so they pin *"the provider default is used"* rather than which model
     that happens to be this month. The bug was in the test, not the code: pinning a vendor's
     model name is pinning something you don't control.
   - **The repo still contained an entirely different, abandoned project.** The root
     `pyproject.toml` declared `verity-eval` ("local-first RAG evaluation") with torch,
     transformers, sentence-transformers and pinecone as dependencies, plus a matching
     `requirements.txt`, `uv.lock`, a 1.1 GB `.venv`, and a `verity_eval.egg-info/`. Its
     `[tool.setuptools.packages.find] include = ["verity*"]` claimed the SDK's package name from
     the wrong directory. All deleted. The real packages are `verity/pyproject.toml` (SDK) and
     `server/pyproject.toml` (server). `Architechture.md` and `agent.md` went with it —
     pre-reboot documents whose content the README now covers, and whose content had started to
     actively contradict the current design.
   - **Docs moved into `docs/`**, leaving only `README.md` at the root: `architecture.md` (was
     `verity-architecture-and-workflow.md`), `Schemas.md`, `Metrics.md`, `progression.md`, and
     `reference/mlflow.md`. `Schemas.md` and `Metrics.md` deliberately kept their filenames —
     roughly fifteen code comments and both committed design specs refer to them by bare name in
     prose, and moving a file leaves that prose true where renaming it would make fifteen
     comments lie.
   - **Two documentation lies found while doing it, both worth more than the tidying.**
     `Schemas.md` documented six `manifest` columns — `io_schema`, `serving_pattern`, `platform`,
     `confidence`, `review_required`, `declared_overrides` — that no migration ever created, and
     omitted four that exist. The table now marks which is which. And `architecture.md` had no
     section on Falcon at all: it was written before Falcon existed and still claimed three
     agents, one route, and 102/21 tests. Both are the same failure mode — a document that
     described intent and was never re-read against reality.
   - **api-fication is now designed rather than open.** Settled: one container image per promoted
     version, built from the training environment the SDK captures at `assemble()` time (so a
     pickle is never loaded against a different sklearn than it was written with); request schema
     generated from the model's own introspected surface; deploy fires automatically on
     promotion, non-fatal like Falcon; Verity proxies `/models/{name}/predict` to the live
     container. Local Docker first, behind a runtime interface so a cloud runner is a new class
     rather than a rewrite. Scope is narrowed on purpose to tabular/classical ML — sklearn,
     XGBoost, LightGBM — finished end to end before a second model class starts.
   - Correction on the record, because an earlier entry implied otherwise: the plan was for some
     time that Verity would *never* serve inference, and that the customer would always host the
     model with the SDK reporting back. That was my inference from an unanswered question, not a
     decision anyone made, and it had already been written into the Falcon spec as settled fact.
     Verity serves; self-hosting plus SDK telemetry stays as the secondary path.

9. api-fication is in — Verity serves the models it promotes. A version that reaches
   `production` is now built into its own container image, started, health-checked, and put
   behind `POST /users/{user_id}/models/{name}/predict`. This is the first entry where "the
   deployment side ends" is literally true rather than aspirational.
   - **One image per version, built from the training environment.** The SDK captures its own
     `scikit-learn`/`numpy`/`scipy`/`cloudpickle`/Python versions at `assemble()` time and ships
     them; the image is built from those pins. A pickle is only reliably loadable against the
     versions that wrote it, so a single shared serving image was never an option — and the
     capture has to happen client-side, because introspecting on the server would faithfully
     report the wrong machine. A free consequence: the artifact is copied into the image, so the
     serving container needs **zero credentials**, the same principle the eval sandbox already
     had, reached from a different direction.
   - **The request schema is measured, not guessed.** `execution.sandbox.introspect()` reads
     `n_features_in_`, `feature_names_in_`, `classes_` and `predict_proba` off the fitted
     estimator inside the same scrubbed subprocess `predict()` already ran in, at ingest, beside
     Hawkeye. Structure is a fact about the object; only semantics need an LLM. `feature_names`
     being None is a real answer — it makes the served API positional rather than named, instead
     of inventing column names.
   - **`manifest.io_schema` is populated for the first time.** It had been specced in Schemas.md
     since the first draft and never created.
   - **`telemetry_event.inputs` and `.prediction` are non-null for the first time in this
     project's history.** They were created with Falcon and left empty because a customer-hosted
     model has no reason to ship payloads back. Verity serving is what makes them writable, and
     therefore what unblocks drift detection — that is why serving came before the drift metrics
     rather than after.
   - **Deploy is non-fatal, like Falcon.** It runs after the version is already `production`, so
     a build failure writes a `failed` deployment row and returns `deployment: null` rather than
     500ing a promotion that genuinely succeeded. Verified live by pointing the server at an
     unreachable Docker daemon: `DockerRuntime` raised, `deploy()` recorded the reason in the
     real database, and the orchestrator swallowed it — all three layers behaved.
   - Verified live end-to-end: a real 585 MB image built and started, the proxy returned real
     predictions, a second upload under the same name promoted and **tore down the container it
     replaced** (old one `Exited (0)`, proxy re-routed with no intervention), and telemetry rows
     landed carrying inputs and predictions.
   - **Two bugs found by running it for real, not by tests.** The SDK's 60s HTTP timeout could
     not survive a cold container build (~3 min), so the client reported `ReadTimeout` for a
     request the server went on to complete successfully — raised to 600s and made configurable.
     And `uv sync` without `--extra dev` silently pruned pytest from the server venv, so
     `uv run pytest` fell back to the *global* interpreter; the suite kept passing against the
     wrong packages, and a pandas test that should have skipped "passed" by accident. Fixed with
     `uv sync --extra dev`, after which the full suite runs on the venv it claims to.
   - **One honest loose end:** `manifest.serving_pattern` was created and is never written.
     Stamping it would mean updating an append-only evidence row after the fact, and the
     `deployment` row already records how a version is served. It stays empty rather than being
     written dishonestly; a later migration drops it if nothing claims it.
   Still not automated past here: drift and data-quality metrics (now unblocked), alerting (V7),
   the `agent_run` audit trail, comparative promotion gating, and anything beyond a single
   local replica — deployments live and die with the machine running Verity.

10. Falcon detects and notifies now — what entry 9 still listed as "alerting (V7)" moved
    forward into V1, brought closer by api-fication itself: once the proxy measures real
    production latency (entry 9) and sees real production inputs, comparing live traffic
    against itself rather than against a cold-sandbox figure stopped requiring anything V3's
    analytics store was supposed to unlock first.
    - **Two checks, zero LLM calls, reusing machinery that already existed rather than
      reimplementing it.** `server/agents/brain4/falcon/detect.py`'s `detect_systemic_anomaly` compares
      a version's trailing 15 minutes of traffic (`error_rate`, then `latency_p95_ms`) against
      the 15 minutes before that — never against `eval_reference`, which is a cold-sandbox
      estimate that always looks better than real traffic and would just manufacture false
      alarms. `detect_quality_anomaly` re-runs Nat's own `score()`/`apply_thresholds()` against
      accumulated delayed labels, against the exact `metric_set` and thresholds frozen at
      promotion time — not a second scoring implementation, the same one. Below
      `WINDOW_MIN_EVENTS=20` events in either window, or `MIN_LABELS=30` accumulated labels,
      both are a deliberate no-op: a handful of events producing a scary-looking number is
      noise, not signal.
    - **No scheduler, no poller — both checks run inline, triggered by the events that already
      move data.** `check_systemic` fires from `TelemetrySink.flush()` (once per distinct
      `model_version_id` in the batch, after the write succeeds) and from `POST /telemetry`,
      covering both a Verity-served model and a customer-hosted one reporting through the SDK.
      `check_quality` fires from the new `POST /predictions/{prediction_id}/outcomes` once its
      batch of labels lands. Every call site wraps the check in its own `try/except` on top of
      the check's *own* internal one — belt and suspenders around the one rule that must never
      break: a detection bug can never turn a successful write into a failed response.
    - **`prediction_id`, minted before the row that would hold it exists.** The proxy's
      `predict()` generates `pred_<uuid4>` before calling the container, not read back from a
      database insert — `TelemetrySink` only queues the write, so the bigint `telemetry_event.id`
      doesn't exist yet when the response goes out, and a customer reporting a delayed outcome
      needs something to correlate against immediately. New `label_event` table, upserted on
      `(telemetry_event_id, instance_index)` so a corrected label overwrites rather than
      double-counts.
    - **The row is the truth; email is best-effort on top of it.** `record_and_notify` writes a
      new `alert_event` row unconditionally, first, then attempts an email via AWS SES (same
      account api-fication's S3 usage already lives in) only if the model has a registered
      `alert_email` — a raising or failing send is swallowed and never un-writes the alert.
      `emailed_at` staying null is the only record delivery didn't happen; nothing retries it.
    - `alert_email` threads all the way from `verity.assemble(model, ..., alert_email=...)`
      through `upload()` → `/ingest` → `orchestrator.build_artifact()` →
      `server/agents/brain3/fury/registry.py`'s `register()` → `create_model()`. Deliberately one-way:
      the existing-model branch of `register()` never touches a model's `alert_email` on a later
      version's upload, so re-uploading an already-registered model can't silently change who
      gets notified.
    - **Verified live, not just against the unit suite — with one constraint worked around
      rather than fought.** `check_systemic` compares two windows exactly 15 minutes apart by
      `occurred_at`, which is set server-side and isn't backdateable through any API; genuinely
      exercising it with two real, temporally-separated windows would cost ~30 real minutes of
      waiting for one verification step, which wasn't worth burning. What *was* run for real:
      started the server, used `verity --demo` to get a promoted, Docker-deployed model, sent 35
      clean predictions in one burst (one of 36 attempts hit the unrelated flake noted below) —
      `GET /models/{id}/alerts` stayed empty, confirming
      `check_systemic` runs without error and correctly stays silent with no aged baseline window
      yet (not a false negative; there was nothing 15-30 minutes old to compare against). Then,
      against the same model, reported 32 deliberately wrong outcomes
      (`actual = 1 - predicted`) through the new outcomes route — three real `quality` alerts
      fired once `MIN_LABELS` was crossed, detail `{"metric": "accuracy", "op": ">=", "value":
      0.75, "actual": 0.0}`, thresholds read back verbatim from the promoting `eval_run`. A
      second version was
      assembled with `alert_email="ops@example.com"` set and put through the same wrong-outcome
      burst specifically to exercise the SES-failure path (no `SES_SENDER`/SES-authorized
      credentials configured in this environment — only S3's, which don't authorize
      `ses:SendEmail`): two more alerts fired, `emailed_at` stayed null on every alert across
      both runs, and every triggering request — `/predict`, and all 63
      `/predictions/.../outcomes` calls — returned 200. The systemic check's own comparison
      arithmetic is what `test_falcon_detect.py` and `test_falcon_monitor.py` prove instead, with
      synthetic timestamps exactly 15 and 30 minutes apart — that is the actual proof of
      correctness for that half, not a claim of a live soak test that wasn't run.
    - **Found live, not a regression in this feature:** two of 171 live requests logged during
      this verification hit a
      transient `httpx`/Supabase `RemoteProtocolError: Server disconnected` inside
      `find_model`/`find_production_version` — pre-existing code this task didn't touch, both
      simple retries, named here for the record rather than silently absorbed.
    - **Accepted risks, named in the design spec, not solved here:** one global
      `RELATIVE_INCREASE_THRESHOLD` for every model regardless of how bursty its traffic
      naturally is; a model whose customer never reports a single outcome is invisible to
      `check_quality` forever, indistinguishable from "the model is fine"; each window only ever
      compares against its immediate predecessor, so a slow decline spread across many windows
      never trips any single comparison (needs a longer historical baseline — the analytics store
      V3 already earmarks for telemetry volume, not invented here); best-effort email only, no
      retry queue for a failed SES send.
    - **Security finding surfaced during implementation, deliberately not fixed:**
      `POST /predictions/{prediction_id}/outcomes` has no ownership check. Crucially, this does
      **not** depend on leaking anyone's `prediction_id`: `/predict` is equally unauthenticated,
      so an attacker can mint their own `prediction_id` for free by calling `/predict` against
      the target model, then report whatever outcome they like against it. Same class of gap
      `/ingest`, `/telemetry`, and `/predict` already carry by the standing, already-reasoned
      decision that no route has auth until V1.5 — securing this one route alone would be close
      to worthless, since it'd only confirm a caller owns something trivially self-mintable.
      Called out specifically here because this route feeds directly into the alerting signal,
      and **suppression is the sharper risk than manufacture**: fabricating CORRECT outcomes to
      hide a genuinely degraded model's accuracy is silent and indistinguishable from healthy —
      worse than a false alarm, which is merely noisy and self-correcting. The real fix is V1.5
      auth on `/predict` (closing where a `prediction_id` can be minted), not a check here. This
      flips from "acceptable" to "must fix before V7 ships" once Falcon acts autonomously on its
      own signal — today a human always reviews the alert first, bounding the blast radius to
      wasted attention rather than an automated action.
    Still not automated past here: input drift detection (a separate mechanism — needs a
    distributional distance metric that doesn't exist yet), autonomous retraining (a human
    decides, always), the `agent_run` audit trail, comparative promotion gating, and anything
    beyond a single local replica.

11. Container serving can now run on AWS ECS Fargate instead of only local Docker — done
    specifically to get CloudWatch Logs for free and a serving process that survives
    independently of wherever the local server happens to be running. `serving/runtime.py`
    was already built with a `ContainerRuntime` seam anticipating exactly this (`build` /
    `run` / `stop`, `DockerRuntime` the only implementation); `FargateRuntime` is the second
    one, selected via `VERITY_CONTAINER_RUNTIME=docker|fargate` (`deploy.py`), defaulting to
    `docker` so nothing about existing local dev changes unless explicitly opted in.
    - The seam had a real gap once a second implementation actually needed it:
      `deploy.py` hardcoded `f"http://localhost:{host_port}"` rather than trusting the
      runtime to say where it's reachable — invisible while Docker was the only
      implementation, since `localhost` was always correct by construction. `run()` now
      returns `endpoint_url` directly; `host_port` is optional in the dict and nullable in
      the `deployment` row, meaningful for Docker's ephemeral port, absent for Fargate.
    - `build()` delegates the local `docker build` to an internal `DockerRuntime`, then
      pushes to ECR. `run()` registers a new revision of one task definition family, launches
      with `assignPublicIp=ENABLED` (the server calling this runs locally, not inside the
      VPC), polls until the task reaches `RUNNING`, then resolves its ENI to a public IP.
      `stop()` is a direct `ecs.stop_task`. Task lifecycle matches Docker's exactly: a
      version's task runs until a new promotion under the same name replaces it — no
      autoscaling, no idle-shutdown, the same "single replica" risk api-fication already
      accepted, not a new one.
    - **A real bug found live, not by review:** `docker-py`'s `images.push()` does not raise
      on a failed push by default — it returns the streamed log as an opaque object, and any
      `error` entry in it is silently ignored unless the caller checks. An early version of
      `_push_to_ecr` didn't check, so a real push against the real ECR repo silently produced
      zero images while `build()` reported success — only surfaced because the live Fargate
      test then failed downstream with a confusing `CannotPullContainerError`. Fixed by
      requesting the decoded stream (`stream=True, decode=True`) and raising
      `ContainerRuntimeError` on any `error` entry, with a test that proves the raise actually
      fires (and that the message isn't a redundant double-wrap of itself — a second real bug
      the fix's own review caught before it shipped).
    - **Live-verified twice, at two different layers.** First, the isolated runtime test
      (`test_a_real_model_deploys_to_fargate_and_answers_health`, gated behind
      `@pytest.mark.aws` and `VERITY_RUN_FARGATE_LIVE_TEST=1` — never inferred from the
      presence of AWS credentials, matching the existing `@pytest.mark.docker` precedent but
      opt-in instead of auto-detected): a real image built, pushed, launched as a real Fargate
      task, reached `RUNNING`, answered `/health`, stopped. Second, the full app stack end to
      end: `VERITY_CONTAINER_RUNTIME=fargate`, a real `verity --demo` promotion, a real
      deployment row with `endpoint_url` a genuine public IP (not `localhost`) and
      `host_port` null, `/predict` answered correctly both through Verity's own proxy route
      and by hitting that public IP directly from outside the VPC. The task was stopped and
      confirmed gone afterward.
    - Two transient failures along the way, neither a code defect: IAM policy propagation
      delay right after permissions were granted (resolved itself within minutes, confirmed
      by a standalone reproduction outside pytest), and one demo run that legitimately failed
      its own eval gate on an LLM-proposed `resource.cpu_time_s` threshold too tight for a
      trivial demo model — ordinary Nat threshold-proposal noise, not related to Fargate.
    - **Accepted risks, named in the design spec, not solved here:** no autoscaling or
      idle-shutdown (a continuously-billed task for as long as it's the live version); a
      real cold-start on every replacement, on top of whatever the image build/push took; a
      fresh public IP per task with no load balancer or stable DNS name in front of it.

12. The frontend gets a Models tab — a real browsable registry, not just an upload form that
    forgets what you gave it. Four new read-only routes (`GET /users/{user_id}/models`,
    `GET /models/{model_id}/versions`, `GET /model_versions/{model_version_id}`, `GET
    /model_versions/{model_version_id}/download-urls`) back a new `server/registry.py`
    module, kept deliberately separate from `orchestrator.py` — one assembles a response
    from values just computed mid-pipeline, the other re-queries already-stored rows for a
    version created any time in the past.
    - The two list routes return an empty list for an unknown user/model rather than
      404 (no user table to check existence against); the two detail routes 404, since
      those are keyed to one specific thing just clicked on. Deliberately asymmetric, not
      an inconsistency.
    - The detail route's response is shaped to match the frontend's existing `IngestResult`
      type exactly, which is what lets `client/src/components/version-detail.tsx` reuse
      `EvidenceReport` completely unmodified — the same component now renders both a
      just-uploaded result and a version pulled back up later.
    - Downloads are presigned S3 URLs (15-minute expiry), generated on request — no file
      bytes pass through the Verity server, matching how MLflow itself handles an
      S3-backed artifact store.
    - **Live-verified via the real `verity` SDK**, not the browser's demo form: two
      versions of one model uploaded back to back (one failed its eval gate, one promoted
      to `production` with a real local Docker deployment), then confirmed through the new
      routes end to end — both versions listed newest-first under their shared model, the
      detail route rendering correctly for both the passing and failing version, and a
      presigned artifact URL that produced a real `200` download of the actual pickled
      bytes.
    - **Found and fixed along the way, not a code bug:** a fresh worktree's venv had never
      had `uv sync --extra dev` run, so `uv run pytest` was silently resolving to some
      other environment lacking `supabase` — the exact standing gotcha this project's own
      task briefs already warn about. One test's report was rejected by review for
      claiming a test count without pasting real command output, which is what caught it;
      fixed by running the sync once, no code changes needed.
    - Out of scope, named in the design spec: run comparison, metric-over-time charts,
      search/filtering, tagging, and promotion/staging buttons — browse, detail, and
      download only, not a full MLflow reimplementation.
    - **Accepted risk, not solved here:** the download route makes a model's artifact
      bytes reachable by anyone who can reach the server and guess or already knows a
      `user_id` — the list routes enumerate model/version ids from there, so nothing
      after that first guess needs guessing. The 15-minute presigned-URL expiry bounds
      how long a *leaked* URL keeps working; it does not gate who can mint one. Same
      standing "no auth until V1.5" decision every other route already carries, named
      here because this is the first route that hands back the underlying file.

13. Verity becomes a hosted product: real accounts, workspaces joined by invite link, every route
    behind a login, and deploying as the step people pay for. Design in
    `docs/superpowers/specs/2026-11-04-cloud-workspaces-auth-design.md`.
    - **Replaces the old V1.5 plan.** That was organizations sharing one API key. This is
      workspaces, with no API keys: a shared key can't say who did what, and removing one person
      would mean replacing it for everyone. Production callers of `/predict` still need a
      credential, which comes with the payment work.
    - **Promotion stopped deploying.** Deploying is now an explicit step for the owner behind
      `accounts/entitlements.py`. A promoted version doesn't replace what's serving until it's
      deployed, so a retrain can't take an endpoint down by itself.
    - **`tests/test_route_auth.py` walks every route** and fails if one answers without a token,
      so a new route is protected by default. Its first version silently skipped everything in an
      included router, because this FastAPI version keeps those as one wrapped entry. A test that
      the walk sees everything in the OpenAPI schema caught that and now guards it.
    - **An automated security review changed the design, not just the code.** A verification link
      used to set nothing but a flag, leaving the first signup's password in place, so anyone could
      register a victim's email in advance. Tying each link to its signup's password wasn't
      enough either: an attacker could request a link with their own password and wait for the
      victim to open it. So the verify page now asks for the password, and a link and a password
      are only useful together. That also stops mail scanners verifying accounts by opening links.
      Reusable invite links had the same kind of gap: a removed member could simply rejoin, even
      from a new account, so removal now ends all of a workspace's links.
    - **Live-verified on a stand-in, not on real Supabase.** Nineteen acceptance steps passed in
      real Chrome against real Postgres migrated by the real Alembic chain, with S3, the LLM and
      container builds faked. The store ran through a SQL adapter rather than PostgREST, so
      PostgREST's handling of these queries, real Supabase, and real SES delivery are not yet
      verified.
    - **Accepted risk, and the blocker for launch:** `orchestrator.py` opens uploaded pickles in
      the API process with every credential, so anyone holding an invite link can run code on the
      server. Fine among trusted people; not fine for open signup. Tracked as the follow-up in the
      design doc, with hosting, the open Fargate port, and an upload size limit.

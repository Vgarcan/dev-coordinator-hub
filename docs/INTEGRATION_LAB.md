# Integration Lab v1 — Assign, execute, review

**Status:** experimental, opt-in. The branch implements a local Django queue with a one-shot Python worker, not a production orchestrator. Offline HTTP tests use a fake Ollama service; live inference on the owner's machine remains a separate gate.

## Table of contents

1. [What the pilot proves](#what-the-pilot-proves)
2. [VM setup](#vm-setup)
3. [First assignment — simulator](#first-assignment--simulator)
4. [Second assignment — Ollama](#second-assignment--ollama)
5. [Machine contract](#machine-contract)
6. [Recovery and security](#recovery-and-security)
7. [AI Hub integration](#ai-hub-integration)
8. [Acceptance and next step](#acceptance-and-next-step)

## What the pilot proves

The coordinator owns work, assignment and acceptance; the worker owns execution. An authorised staff member selects one fixed diagnostic, a registered worker and an explicit provider/model. Django records an immutable fixture snapshot and assignment UUID. The worker polls its own queue, atomically claims one job, performs one classification and returns a bounded result. Django creates the thread reply and audit event in the same transaction. The person reviews the result against the expected label and accepts or rejects it.

The task is linked to the fictional UI project → US-124 → DEMO-003 → THR-001. This is a safe proof of the communication mechanism, not a claim that the existing fictional work item has been completed. The assignment is persisted independently. The public Pages mock and static catalogue are unchanged.

States: queued → running → review → done/rejected. A provider error becomes failed; staff can cancel queued, running or review jobs. A wrong label cannot pass review. The typed result is not a permission or a command.

## VM setup

Use a disposable AlmaLinux 9 VM with approximately 2 vCPU, 4 GB RAM and 20 GB disk for Django/SQLite and the worker (suggested sizing, not a measured minimum). The GPU and model stay on a separately approved Ollama server. Admin installs Git and a distribution-supported Python 3.11–3.14 with venv support if missing. The commands below assume Python 3.12 is already present; substitute the actual supported interpreter. Run the application as an ordinary non-root user. No Docker, CWP or paid AI account is required.

```bash
git clone --branch feature/integration-lab https://github.com/Vgarcan/dev-coordinator-hub.git
cd dev-coordinator-hub/backend
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m scripts.lab_credentials
```

The last command exclusively creates two ignored owner-only environment files. The server file contains only a bearer digest, actor name and job scopes; the worker file contains the corresponding random secret. It never prints the secret. Do not copy these files to GitHub or overwrite an existing deployment's grants. This recipe uses a fresh VM and database.

**Terminal A — coordinator:**

```bash
source .venv/bin/activate
set -a
source .lab-server.env
set +a
export DJANGO_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
export DJANGO_DEBUG=0
export DJANGO_ALLOWED_HOSTS=127.0.0.1,localhost
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver 127.0.0.1:8000 --noreload --insecure
```

The Django development server with DEBUG disabled does not serve static assets by default. For the disposable, loopback-only experiment, the above command uses `--insecure` only to render the static UI. Do not use this flag for a production deployment. The session key generated above is ephemeral: use a securely persisted key for any lasting installation.

From a laptop, open an SSH local port forward to the authorised VM, for example `ssh -L 8000:127.0.0.1:8000 lab-user@VM_HOST`. Then use `http://127.0.0.1:8000/admin/` in the laptop browser, sign in, and go to the cockpit at `/`. Do not expose port 8000 to the Internet or connect Pages to this private API. The browser link **Integration Lab · Assign work** only appears for permitted staff while the lab is enabled.

## First assignment — simulator

1. Open Integration Lab, select Case 01 (missing synthetic dependency), worker `ollama-lab`, provider **Fixture simulator**, and press **Approve & assign**. Observe the queued UUID.
2. In terminal B (same VM, backend directory), run:

```bash
source .venv/bin/activate
set -a
source .lab-worker.env
set +a
python -m scripts.lab_worker --once --simulate
```

3. Refresh the assignment. It should show Review required, result `dependency`, the matching fixture, thread reply and assigned/claimed/result_received timestamps.
4. Accept it. The state should become Accepted, with the owner event. Repeat the worker invocation: it must not execute that job again.
5. The fixture provider is deliberately deterministic, **not an AI model**. This verifies communication and state transitions without Ollama or charges.

## Second assignment — Ollama

An authorised operator verifies the local server, its installed local model and network restriction first. Do not enable cloud credentials or choose cloud-routed models. On terminal B, keep the same worker grant and set an explicitly allowed private IP only if the Ollama server is not local:

```bash
export DCH_OLLAMA_ENABLED=1
export DCH_OLLAMA_URL=http://127.0.0.1:11434
export DCH_OLLAMA_MODEL='YOUR_EXACT_INSTALLED_LOCAL_MODEL'
# For a different LAN server, replace URL with its approved RFC1918 IP
# and set DCH_OLLAMA_ALLOWED_LAN_IP to that same IP.
export DCH_OLLAMA_TIMEOUT_SECONDS=60
python -m scripts.ollama_pilot --inventory
```

Choose **Ollama** and the exact installed model name in the staff assignment form. Start with one fixture. Run:

```bash
python -m scripts.lab_worker --once
```

The reference worker calls the existing bounded adapter, which inventories the model and makes one non-streaming generation request. No tools, shell commands, repository access, paid fallbacks, model downloads or arbitrary prompts. The adapter rejects common cloud tags and remote-model inventory metadata; this does not independently prove a trusted Ollama server cannot proxy requests. Review the real server configuration and observe inference locally. HTTP timeouts are per network operation, not a hard end-to-end wall-clock guarantee.

Refresh and review the result. Test a valid but incorrect label, an unavailable provider, and repeated delivery using the offline test coverage before any wider rollout. For live quality evaluation use all six fixed fixtures and record case pass/fail, model tag, latency and available resource telemetry; do not infer general coding competence from this small experiment.

## Machine contract

All paths are relative to the private DCH origin and use `Authorization: Bearer <secret>`. With `DCH_LAB_ENABLED=1`, a grant needs `jobs:read` and `jobs:write` for project `ui`. A worker is identified by its grant, never by a supplied actor field. Other workers' jobs are not exposed.

| Method | Route | Scope | Behaviour |
| --- | --- | --- | --- |
| GET | /api/v1/projects/ui/jobs/ | jobs:read | Oldest 20 queued assignments for this actor |
| GET | /api/v1/projects/ui/jobs/{id}/ | jobs:read | Own assignment status and reply ID |
| POST | /api/v1/projects/ui/jobs/{id}/claim/ | jobs:write | Empty JSON object; atomically claim, get unique attempt ID |
| POST | /api/v1/projects/ui/jobs/{id}/complete/ | jobs:write | Attempt UUID, result and error; atomic completion |

The JSON assignment contains `id`, `kind: diagnostic-classification.v1`, `project`, `story`, `task`, `thread`, `worker`, `case`, `diagnostic`, `provider`, `model`, `state`, `attempt`, `result`, `error` and `reply_id`. The expected answer is not sent by the API. Fixtures are checked into this public development repository, so this is not a blind benchmark.

Completion example (illustrative UUID):

```json
{"attempt":"47c8dffd-fc89-4952-9823-2b64ea06c47d","result":"dependency","error":""}
```

Valid labels: configuration, dependency, test_failure, unknown. Failure uses an empty result and a fixed error code (provider_unavailable or invalid_assignment). No untrusted free-form output. An identical completion can be replayed and yields the same reply ID, even after human review; a conflicting or already-claimed request returns 409. Claims intentionally cannot be replayed to start another inference. Invalid scope/transport returns 403, unknown job/token or disabled API rejects access (404/401), malformed JSON returns 400, DB contention may return 503. Workers must reconcile uncertain claims/completions through GET and the staff view, not automatically repeat inference.

The reply belongs to THR-001. With a separately approved `evidence:write` grant, a worker can attach a PNG/JPEG to its reply using the existing [evidence route](AGENT_API.md#screenshot-evidence) and the returned reply ID. No screenshot is manufactured by this classifier. Staff can open the private story gallery from the assignment. The normal public demo thread will never show this private reply.

## Recovery and security

- Staff authorisation and CSRF protect assignment/review. Worker grants are separate, scoped and opt-in. Lab paths use no-store responses; HTTP is loopback-only except the existing API's secure-transport rule. The reference client explicitly accepts only a numeric loopback URL and does not redirect or use proxies.
- One active running assignment per worker identity is enforced by a database constraint. The worker runs once and exits. Do not start multiple identities on one GPU concurrently during the pilot.
- If the worker dies or a claim receipt is lost, the record remains Running. Inspect the worker and confirm it is stopped; cancel the stale job and create a fresh assignment explicitly. Cancellation closes the record and prevents further result writes; it does not kill an in-flight inference. Do not assign new work to that identity until its old process has stopped.
- A submitted result is an assertion by the authenticated worker, not independently attested model execution. The simulator is marked fixture, and a live result needs separate observation on the machine. Database administrators could alter rows; events are append-only at the application layer, not tamper-proof.
- Disable with DCH_LAB_ENABLED=0 and restart Django; revoke a worker by removing its grant. Existing records remain. Do not use personal or company logs, real work tasks or public GitHub Issues as executable inputs.
- Production gates still open: multi-project runtime data, task approval expiry/version signatures, credential lifecycle and separate OS identities, rate limiting, hard deadlines/heartbeats, secure remote TLS, backup/retention, real evidence and sandboxed code workers.

## AI Hub integration

Audit of AI Hub cockpit main at commit `2721bdaf6a0cb807cece36e5f401b16f85e8f802`: `command_centre/urls.py` explicitly describes its JSON routes as same-origin session-authenticated, CSRF protected; it has an internal run creation endpoint and session detail endpoints. Those are not a verified external agent/pipeline service contract. No AI Hub files have been modified.

**Proposed, not implemented:** an AI Hub adapter reads an assigned DCH job; starts the explicitly selected AI Hub agent or pipeline through a machine-authenticated API; retains the returned run ID; polls that run's status; submits a validated result/evidence reference to DCH. AI Hub remains reusable and owns provider, model, tools and execution. DCH owns project/story/task, assignment, approval, status, thread and acceptance.

For a separate AI Hub PR, agree a versioned external endpoint contract such as POST /api/v1/agents/{id}/runs/ or POST /api/v1/pipelines/{id}/runs/ and GET /api/v1/runs/{id}/. Require scoped credentials, explicit execution permission, a stable idempotency key (DCH job + attempt), structured input/output schemas, allowed tool policy, correlation/run IDs, failure/status semantics and bounded polling. Verify actual paths with that repository's maintainers rather than calling these illustrative proposals. Never reuse browser cookies as machine credentials. Codex/Claude CLIs can later have their own bounded adapters; no integration is assumed.

## Acceptance and next step

| Evidence | Status |
| --- | --- |
| Staff assigns fixed work and a registered worker can see only its own queue | Automated Django test |
| Worker claims once, calls local HTTP adapter, sends result, thread reply + events persist | Automated live Django HTTP test with fake Ollama |
| Replay, cross-actor denial, revocation/default off, CSRF, invalid payload, wrong label, cancellation and serial claim | Automated tests (see test_lab.py) |
| Staff UI assignment and acceptance across mobile/desktop widths | Opt-in Chrome test in CI |
| Real Ollama model on authorised AlmaLinux lab | Pending owner-run VM smoke test; no credentials or remote access used here |
| AI Hub external integration, production task dispatch, paid CLI integration | Not implemented |

From backend run `python manage.py test dashboard.test_lab --noinput` using the local development settings, or `python scripts/verify.py --full` for the whole suite. Run the browser test with `DCH_LAB_BROWSER_TEST=1 python manage.py test dashboard.test_lab_browser` if Playwright and Chrome are installed. This proof advances FR-04/05/06/08/11/13 and NFR-SEC/REL/UX but does not close the original PDD's private GitHub, repository/CLI or production security gates (#4, #5). The next experiment is the owner-supervised real Ollama run, then a small AI Hub endpoint spike.

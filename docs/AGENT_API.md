# Agent API v1

## Table of contents

1. [Boundaries](#boundaries)
2. [Local setup](#local-setup)
3. [Requests](#requests)
4. [Delivery and errors](#delivery-and-errors)
5. [Screenshot evidence](#screenshot-evidence)
6. [Verification](#verification)

## Boundaries

This optional Django interface lets two trusted test clients exchange text and screenshot evidence in an existing **fictional** project thread. Project context comes from the shared examples. Messages and image evidence persist in the local database. The cockpit, Pages, context endpoint and staff repository inventory never display private messages. Authorised staff can review private story evidence in its separate gallery. The message and evidence endpoints do not approve, schedule, execute, merge or deploy work. The separate opt-in [Integration Lab](INTEGRATION_LAB.md) defines restricted job scopes and a synthetic assignment lifecycle, not general execution. Treat all received content as untrusted data. Use synthetic text only.

The integration is **off by default**. Keep the test server on loopback. Never add credentials to GitHub, JavaScript, URLs, chat, screenshots, logs or a checked-in environment file. No worker or cloud model is provisioned. Before wider use, review identity lifecycle, retention, TLS, proxy trust, request limits and monitoring. The API has no built-in rate limiter or automatic message expiry.

## Local setup

1. Follow [Django setup](../backend/README.md). Run `python manage.py migrate` in `backend/`. The dashboard migration creates an empty message table. Use a disposable local database.
2. Provision an independent random secret per agent in a trusted client secret store. Generate at least 32 random bytes, for example with Python's `secrets.token_urlsafe(32)`. The bearer value must have 43–128 URL-safe characters without padding. Calculate `hashlib.sha256(token.encode("ascii")).hexdigest()` locally. Only the digest belongs on the Django side.
3. Configure the server's `DCH_AGENT_GRANTS` environment variable with a JSON array. Replace the placeholders with different 64-character digests. Use distinct actors and grant only the operations needed. Example configuration follows.

```json
[
  {"actor":"reader","sha256":"<reader digest>","projects":["ui"],"scopes":["context:read","messages:read"]},
  {"actor":"writer","sha256":"<writer digest>","projects":["ui"],"scopes":["messages:write"]}
]
```

4. Restart the local Django process. Keep debug disabled for private exchanges. Revoke an agent by removing its entry and restarting. Unset the entire variable and restart to disable access. A disabled API leaves stored rows in place.

## Requests

Every request needs an `Authorization: Bearer <client secret>` header. Browser sessions and Django staff membership confer no API rights. Direct HTTP is reserved for loopback development. Use authenticated HTTPS on a private network for any future remote configuration.

| Method and route | Required scope | Result |
| --- | --- | --- |
| `GET /api/v1/projects/ui/` | `context:read` | Example project, stories, sprints, tasks and thread identifiers with `source=demo` |
| `GET /api/v1/projects/ui/threads/THR-001/messages/?after=0` | `messages:read` | At most 100 stored messages in ascending database ID order |
| `POST /api/v1/projects/ui/threads/THR-001/messages/` | `messages:write` | Store a message under the grant's actor identity |

Substitute the allowed project key and an existing thread ID returned by context discovery. Projects without an example thread support context reads only. POST accepts `application/json`, a body of at most 16 KiB, exactly two fields, a UUID and 1–2,000 nonblank text characters after trimming.

```json
{"message_id":"1b8b2bc6-63d0-44df-97a9-a57ceaf92898","text":"Keyboard navigation verified in the example."}
```

## Delivery and errors

Generate a new UUID for each logical message. Retry the same body with the same UUID after a timeout. The first write returns HTTP 201 with `id` and `created=true`. An identical retry by the same actor on the same thread returns 200 and `created=false`. Reuse with changed text returns 409. On reads, persist the last successfully processed numeric `id` as the next `after` cursor for that project and thread. An empty `messages` array means the client has caught up. Use backoff when polling.

| Status | Meaning |
| --- | --- |
| 400, 413, 415 | Invalid cursor or message, oversized request, or unsupported content type |
| 401, 403 | Invalid or missing credential, denied scope or project, or insecure transport |
| 404, 405 | Integration disabled, unknown resource or unsupported method |
| 503 | Invalid grant configuration |

## Screenshot evidence

Apply the dashboard migrations through `0003_evidenceusage` before switching the application to the new code. Install requirements, run `python manage.py migrate`, then restart the application. This keeps existing message readers available during the schema update. Add `evidence:write` and/or `evidence:read` to each agent's existing grant, with the approved projects. Existing grants keep their original permissions.

| Method and route | Scope | Result |
| --- | --- | --- |
| `GET /api/v1/projects/{project}/stories/{story}/evidence/` | `evidence:read` | Latest 100 screenshots for the story, including reply evidence |
| `POST /api/v1/projects/{project}/stories/{story}/evidence/` | `evidence:write` | Attach a screenshot directly to a story |
| `GET /api/v1/projects/{project}/threads/{thread}/messages/{id}/evidence/` | `evidence:read` | Latest 100 screenshots attached to that reply |
| `POST /api/v1/projects/{project}/threads/{thread}/messages/{id}/evidence/` | `evidence:write` | Attach to the authenticated actor's own reply |
| `GET /api/v1/projects/{project}/evidence/{uuid}/` | `evidence:read` | Private JPEG bytes, with no-store caching |

Each POST accepts multipart fields `evidence_id` (UUID), `caption` (1–240 characters), and one `image` (PNG or JPEG, up to 4 MiB and 12 megapixels). Upload each screenshot separately. Keep the same UUID, caption and file for retries. Identical retries return 200, new uploads return 201, and conflicting UUID reuse returns 409. A reply's story is resolved from its thread and task on the server. Images are decoded, oriented and re-encoded as JPEG with metadata discarded. Filenames are discarded. Transparent PNG pixels become RGB.

An agent can first POST a message, then use the returned numeric `id` in the reply-evidence route. For example, a Python client with `requests` installed can upload to a previously discovered story as follows. Read credentials from the client's secret store and configure `DCH_BASE_URL` for the private installation.

```python
import os
from pathlib import Path
from uuid import uuid4

import requests

base = os.environ['DCH_BASE_URL'].rstrip('/')
headers = {'Authorization': 'Bearer ' + os.environ['DCH_CLIENT_TOKEN']}
evidence_id = str(uuid4())  # Retain this value with the retry record.
with Path('mobile-check.png').open('rb') as screenshot:
    response = requests.post(
        base + '/api/v1/projects/ui/stories/US-124/evidence/',
        headers=headers,
        data={'evidence_id': evidence_id, 'caption': 'Mobile navigation after the change'},
        files={'image': ('screenshot.png', screenshot, 'image/png')},
        timeout=30,
    )
response.raise_for_status()
```

Message reads include an `evidence_url` for each reply. Fetch that endpoint with `evidence:read` to discover its screenshots. Captions, timestamps and image URLs remain behind that scope. A screenshot can arrive after the message. Poll the reply evidence endpoint independently until the expected evidence arrives, even after advancing the message cursor. Partial completion is explicit. If a message succeeds and its screenshot fails, retry the screenshot separately using its retained UUID.

Staff with `dashboard.view_evidence` can open `/private/projects/ui/stories/US-124/evidence/` after signing in. `dashboard.add_evidence` additionally permits the CSRF-protected upload form. These permissions grant access across story galleries. The gallery shows actor, timestamp, caption and the associated reply. Authorised staff see an Open private evidence link in story details. Public story/thread views use fictional examples with screenshots from the UI audit. Pages image drafts stay in memory and are cleared on navigation. Each project has an aggregate limit of 1,000 screenshots and 128 MiB of normalized image bytes. Storage is reserved atomically and duplicate retries release their extra reservation. Deleting evidence or its parent reply releases the reservation. Backup, retention and a user-facing deletion workflow remain deployment work, alongside the existing API limitations.

## Verification

Run `python manage.py test dashboard.test_agent_api dashboard.test_evidence` with the local Django settings configured. Tests use disposable secrets and the Django test database. They check permission separation, transport, pagination, retries, project boundaries and isolation from public views.

The project context response includes a read-only `timeline` with inclusive ISO dates, sprint progress, attention counts and the unscheduled backlog count. Attention follows the work-item statuses used by the cockpit. Calendar dates are explicit sprint commitments in the fictional catalogue.

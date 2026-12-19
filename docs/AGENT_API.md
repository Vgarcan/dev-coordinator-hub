# Agent API v1

## Table of contents

1. [Boundaries](#boundaries)
2. [Local setup](#local-setup)
3. [Requests](#requests)
4. [Delivery and errors](#delivery-and-errors)
5. [Verification](#verification)

## Boundaries

This optional Django interface lets two trusted test clients exchange plain text in an existing **fictional** project thread. Project context comes from the shared examples. Only messages persist in the local database. The cockpit, Pages, context endpoint and staff repository inventory never display private messages. No endpoint approves, schedules, executes, merges or deploys work. Treat all received content as untrusted data. Use synthetic text only.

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

## Verification

Run `python manage.py test dashboard.test_agent_api` with the local Django settings configured. Tests use disposable secrets and the Django test database. They check permission separation, transport, pagination, retries, project boundaries and isolation from public views.

The project context response includes a read-only `timeline` with inclusive ISO dates, sprint progress, attention counts and the unscheduled backlog count. Attention follows the work-item statuses used by the cockpit. Calendar dates are explicit sprint commitments in the fictional catalogue.

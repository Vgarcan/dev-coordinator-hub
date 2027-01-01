# Dev Coordination Hub

An auditable, human-supervised development coordinator: ask for work from the phone in a private site, and run bounded Claude Code / Codex CLI jobs on your own Linux server.

**Current status:** the private site (Dev Office, `backend/`) and the program that runs agents on each server (`runner/`) work today. Agents read projects and answer. The ones you allow also change a copy, in a closed sandbox, and you accept or discard the result from the thread. You can undo any change, bring projects of GitHub and send there what you accept. Nothing merges, goes to GitHub or deploys by itself. See [where the project is](docs/PROJECT_PLAN.md#where-the-project-is).

> **Public-repository boundary:** this repository and its GitHub Pages demo are public. They must never be used for real agent instructions, confidential repo information, credentials, live audit logs, execution authorisations or operational payloads.

## Table of contents

1. [Try the public demo](#try-the-public-demo)
2. [Start with the documentation](#start-with-the-documentation)
3. [How we collaborate on GitHub](#how-we-collaborate-on-github)
4. [Product boundaries](#product-boundaries)
5. [Local preview](#local-preview)
6. [Design system](#design-system)

## Try the public demo

[Dev Coordination Hub — GitHub Pages](https://vgarcan.github.io/dev-coordinator-hub/docs/demo.html)

The **read-only cockpit** groups nine modules under Planning, Delivery and Coordination. Select [Design System](https://vgarcan.github.io/dev-coordinator-hub/docs/demo.html#overview?project=ui) to follow a user story through its sprint, work items and discussion. The public demo uses fictional data only.

Tap **Guide** in the top bar (bottom bar on phones) for a short tour. In [Work](https://vgarcan.github.io/dev-coordinator-hub/docs/demo.html#tasks), expand a message count to follow a discussion or preview a sample reply locally. Nothing is sent or saved.

Agents work inside the private site. Nothing outside it can send them work or read their messages.

## Start with the documentation

- [Documentation index](docs/README.md) — recommended reading order.
- [Project Definition Document](docs/PDD.md) — objective, boundaries, MVP and approvals.
- [Architecture](docs/ARCHITECTURE.md) — public UI vs private control vs Linux worker.
- [Requirements](docs/REQUIREMENTS.md) — traceable functional and nonfunctional requirements.
- [Roadmap](docs/PROJECT_PLAN.md) — phased delivery and exit gates.
- [GitHub collaboration](docs/GITHUB_WORKFLOW.md) — issues, PRs, decisions and evidence.
- [Task protocol](docs/TASK_PROTOCOL.md) — proposed private task and review lifecycle.
- [ChatGPT–agent collaboration](docs/CHATGPT_AGENT_COLLABORATION.md) — how ChatGPT plans, recommends, delegates and supervises.
- [Model selection and budget policy](docs/MODEL_SELECTION_POLICY.md) — verified model choice, reasoning depth and efficiency.
- [Django backend setup](backend/README.md) — local development, Django Admin and a staff-only repository inventory.
- [Frontend workspace](docs/FRONTEND.md) — responsive navigation, shared Django partials, AJAX, detail dialogs and Glassmorphism Pro integration.
- [Decision register](docs/DECISIONS.md) and [risk register](docs/RISKS.md).
- [Security](docs/SECURITY.md).
- [Configuration](docs/CONFIGURATION.md) — install Office and a runner on any Linux system.
- [Claude Code account setup](docs/CLAUDE_PROFILES.md) covers installation, sign-in and switching between profiles.

- [Codex project instructions](AGENTS.md) and [Claude Code project instructions](CLAUDE.md) — small agent briefs; they do **not** replace enforced runtime security.

## How we collaborate on GitHub

**Issues** hold proposals, defects, research and decisions (public-safe only). **Branches and pull requests** hold changes and their reviews. **Markdown documents** hold approved, durable architecture and product context. The **main branch** stays the reviewed source of truth. See [collaboration rules](docs/GITHUB_WORKFLOW.md) and the issue/PR templates.

Real requests, answers and logs stay in each private installation, never in this repository.

## Product boundaries

- User and ChatGPT plan, review and approve; ChatGPT is **not** a continuously-running daemon.
- Each server asks the private site for work over outbound HTTPS. It accepts no inbound connections.
- Agent CLIs run without VS Code and without root, inside a sandbox. Check that your provider's terms allow it for your account.
- No autonomous merge, deployment, destructive operation, or open-ended agent debate.
- The 80% subscription reserve can be set as a maximum on Claude accounts, which report their usage. For Codex it is still a **desired policy**.

## Local preview

```bash
python3 -m http.server 8000 --bind 127.0.0.1
```

Open http://127.0.0.1:8000/ from this repository root. For the local backend, follow [Django setup](backend/README.md).

## Design system

The two renderers share local styles, icons, dialogs and theme preferences. Django retains the original [Glassmorphism Pro](https://vgarcan.github.io/botstrap-css-styles/?theme=glassmorphism-pro) integration. Pages works independently of third-party stylesheets. See [frontend architecture and tests](docs/FRONTEND.md).

# Delivery roadmap — Dev Coordination Hub

**Status:** updated 2027-01-01. No dates or estimates have been committed.

## Table of contents

1. [Where the project is](#where-the-project-is)
2. [Phases and exit gates](#phases-and-exit-gates)
3. [Next](#next)
4. [Definition of done](#definition-of-done)
5. [How progress is measured](#how-progress-is-measured)

## Where the project is

This table is the reference for what works today. Older documents describe the first design, where a private GitHub repository carried the tasks. The private Office site replaced it (D-001).

| Phase | State on 2027-01-01 |
| --- | --- |
| Foundation | Documents and demo exist. The PDD baseline still needs the owner's approval (#1) |
| 0 — Feasibility | Claude Code runs headless on the owner's server. So does Codex, proven with a real account on a copy of the practice shop. The owner confirmed that the company account may be used (D-008) |
| 1 — Read-only proof | **Done**, through Office instead of GitHub: requests go from the phone to the server and answers come back. Agents read a copy of the last commit inside a sandbox |
| 2 — Controlled MVP | **Built, and proven with a real account on a copy of the practice shop** ([results](ROADMAP.md#practice-project)). The owner has not used it yet. An agent with permission changes a copy in a closed sandbox, its tests run there, and the owner accepts, corrects or discards the change from the thread (D-054). Accepted changes can be undone (D-051) |
| 3 — Pilot | Started: requests record their tokens, Claude accounts have usage limits (D-025), several agents can take turns on a request (D-026), and a project manager with departments has answered its first real requests ([results](ROADMAP.md#first-real-tests), D-027, D-028). No comparison with manual work yet |
| 4 — Product evolution | Office is in use for projects, agents, limits and answers. Goals, criteria, questions and decisions replace the empty planning screens (D-032) |

## Phases and exit gates

| Phase | Deliverable | Required evidence / exit gate |
| --- | --- | --- |
| Foundation (now) | PDD, architecture, requirements, security, Issues/PR workflow and public demo | Owner reviews the scope; no operational capability claimed |
| 0 — Feasibility | Headless CLI proof, eligible model and effort catalog, legal/auth check for Claude, secure GitHub private channel | Tool usage allowed, credentials protected, test writes/replies verified |
| 1 — Read-only proof | Poll private task, validate author/version, inspect allowlisted repo and post a report | Entire mobile → GitHub → Linux → GitHub → mobile loop completed without editing source |
| 2 — Controlled MVP | Worktrees, bounded agent edit, tests, independent review, durable events, cancellation | [PDD acceptance](PDD.md#11-mvp-acceptance) proven |
| 3 — Pilot | Multiple approved repos, recovery, resource limits, measured savings | Compare against manual workflow; no privilege boundary violation |
| 4 — Product evolution | Private Django audit viewer and optional richer communication | Demonstrated need and separately reviewed security design |

The existing static UI is a **demo**, not the read-only proof or a connected web control plane.

## Next

The goals and their acceptance criteria are in the [roadmap to the MVP](ROADMAP.md).

1. The owner asks for a change of the practice project, accepts it and undoes it from their phone (D-051, D-054).
2. The owner makes the limited key of GitHub, brings a repository and sends a change (D-055).
3. The owner reads the files of a project from their phone, and decides whether they also want to change them there (D-037).
4. The owner keeps a test key of a service they use and checks a change with it (D-038).

## Definition of done

A change is not done until its Issue outcome is met, a PR shows the actual diff and relevant tests, security/traceability concerns are resolved, owner approval is recorded when required, and documentation is updated.

The first meaningful MVP demonstration is a **controlled and auditable task lifecycle**, not autonomous conversation between LLMs.

## How progress is measured

Record selected model and requested/effective effort when available, total elapsed time, manual hand-offs, attempts, review rounds, defects discovered, failure reasons and reliable provider usage numbers when available. Show unknown or unverified utilisation as unknown, not a precise percentage.

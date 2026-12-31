# Documentation map

## Table of contents

1. [Recommended reading](#recommended-reading)
2. [Where decisions and work live](#where-decisions-and-work-live)
3. [Document lifecycle](#document-lifecycle)

## Recommended reading

| Document | Purpose | Status |
| --- | --- | --- |
| [PDD](PDD.md) | Why the product exists, MVP scope, objectives and acceptance | Draft v0.1 for approval |
| [Architecture](ARCHITECTURE.md) | Logical boundaries, components, trust and deployment | Proposed design |
| [Django frontend](FRONTEND.md) | Shared templates, partials, responsive layout and Glassmorphism Pro integration | Project cockpit · #6, #12, #13, #14 |
| [Functional audit](FUNCTIONAL_AUDIT.md) | Timeline regression, responsive navigation, screenshot evidence and verification limits | Current audit |
| [Agent API](AGENT_API.md) | Scoped example context and local test messaging | Optional Django integration, disabled by default |
| [Requirements](REQUIREMENTS.md) | Testable FR/NFR identifiers and traceability | Initial baseline |
| [Task protocol](TASK_PROTOCOL.md) | Data, states, approval and review hand-offs | Proposed design |
| [ChatGPT–agent collaboration](CHATGPT_AGENT_COLLABORATION.md) | Planning, delegation, approval and communication modes | Proposed design · #8 |
| [Model selection policy](MODEL_SELECTION_POLICY.md) | Choose models/effort economically, monitor limits, justify escalation | Proposed design · #8 |
| [Security](SECURITY.md) | Public/private data, access, execution policy | Mandatory constraints |
| [Project plan](PROJECT_PLAN.md) | **What works today**, delivery phases and exit criteria | Living reference |
| [Roadmap to the MVP](ROADMAP.md) | Goals, acceptance criteria, open decisions and the first real tests | Proposed |
| [GitHub workflow](GITHUB_WORKFLOW.md) | How to communicate, review and preserve evidence | Working agreement |
| [Decisions](DECISIONS.md) | Approved, proposed and unresolved architecture decisions | Living register |
| [Risks](RISKS.md) | Risks, assumptions, dependencies and mitigations | Living register |

## Where decisions and work live

- **Public repository:** product code, public-safe documentation, architectural decisions, generic backlog, PR reviews.
- **Private Office installation:** real requests, answers, agents, limits and the record of changes.
- **Runner on each server:** provider sessions, allowed folders and temporary copies of projects.
- **GitHub Pages:** visual demonstration only, never an authenticated operational control plane.

See [GitHub workflow](GITHUB_WORKFLOW.md) for message ownership and approval rules.

[Configuration](CONFIGURATION.md) explains how to install Office and a runner on another system.

[Claude Code account setup](CLAUDE_PROFILES.md) covers installation, sign-in and switching between profiles.

## Document lifecycle

1. Propose a change in an Issue or a PR, with reason and affected requirements.
2. Edit on a branch; link the corresponding Issue/decision where applicable.
3. Review correctness, security impact and traceability.
4. Obtain the owner's approval where scope, risk, spending or autonomy changes.
5. Merge approved changes to `main`; update [decision register](DECISIONS.md) and related work items.

The Markdown PDD is a repository working copy **derived from the earlier PDD v0.1 draft**. It does not silently claim that the original draft was approved or that design proposals are already implemented.

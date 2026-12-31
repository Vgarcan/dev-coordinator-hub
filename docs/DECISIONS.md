# Decision register

**Source:** PDD v0.1 and subsequent planning. Only rows explicitly marked **Agreed** reflect existing owner decisions; proposed choices are **not** implementation authority.

## Table of contents

1. [Decision log](#decision-log)
2. [How to change a decision](#how-to-change-a-decision)

## Decision log

| ID | Decision / option | State | Reason or next validation |
| --- | --- | --- | --- |
| D-001 | The private Office site is the control channel. Runners connect to it with outbound HTTPS and their own token. Replaces the private GitHub bridge | **Agreed 2026-12-30** | Office already has password, Turnstile and TOTP. Hosts still accept no inbound connections |
| D-002 | Headless Linux, official Codex/Claude CLIs; VS Code optional | **Agreed** | Run without desktop dependence |
| D-003 | Repositories are chosen on demand; do not bulk-import all repos | **Agreed** | Simpler UX and narrower permissions |
| D-004 | No agent execution as root | **Agreed** | Basic host isolation and least privilege |
| D-005 | Public `dev-coordinator-hub` hosts code, docs and Pages UI only | **Agreed** | Distinct from operational control |
| D-006 | Python service, small persistent store / SQLite, outbound polling initially | **Implemented for read-only work** | `runner/` and the `runners` Django app |
| D-007 | Private GitHub control repository and identity/approval model | **Superseded by D-001** | Approval of write tasks is still to be designed |
| D-008 | Enterprise-provided Claude Code use on personal server/projects | **Pending** | Organisation and provider terms must explicitly permit it |
| D-009 | Reserve ~20% of account usage (stop near 80%) | **Available through D-025** | The official programs report both counters. For Codex it has not been checked with a real account yet. New accounts start at 80% |
| D-010 | Private Django audit UI / foro after bridge feasibility | **Proposed** | Avoid building an unnecessary backend before value proof |
| D-011 | Server, sandbox technology, backup and retention | **Pending** | Must be tested in feasibility |
| D-012 | No automatic merges, deployment or destructive operation without owner approval | **Agreed** | Human authority over high-impact changes |
| D-013 | ChatGPT recommends task-specific agent/model/effort and coordination mode, including NO_AI, before owner approval | **Agreed in concept** | Economise token use without sacrificing validation; see #8 |
| D-014 | Dynamic eligible-model catalog, bounded fallback and routing telemetry in Linux | **Proposed** | Verify exact CLI support and subscriptions first; see #8 |
| D-015 | One runner per Linux user. A file on that host sets the allowed zone. Office switches projects on or off inside it and cannot widen it | **Agreed 2026-12-30, changed the same day** | The first version kept every permission on the host. The owner wanted to manage it away from home. An intruder in Office could enable a project of the zone, nothing outside it |
| D-016 | Agents work in a jail on a copy. Results reach the real project only after owner approval | **Agreed 2026-12-30** | bubblewrap needs neither root nor Docker |
| D-017 | Everything that differs between installations lives in `backend/.env` or the runner's `config.toml` | **Agreed 2026-12-30** | The project must be reusable. See [configuration](CONFIGURATION.md) |
| D-018 | Office may show a provider's device code to the signed-in owner. It never receives credentials or pasted codes | **Implemented for Codex** | The code stays in the cache for 15 minutes at most. Claude accounts sign in on the host |
| D-019 | Do not use an environment MCP (such as container-use) as the security boundary. It may be offered later as a tool inside the jail | **Proposed** | An agent chooses whether to use a tool, and container-based ones need Docker access |
| D-020 | The owner manages servers, accounts, default models and agents in Office. Changes that widen access need a fresh TOTP code and are recorded | **Agreed 2026-12-30** | Office sends names and limits from a closed list, never commands or paths. The host checks them again |
| D-021 | A new server pairs with a short code shown in its terminal and typed in Office. The route is open only while the owner allows it | **Agreed 2026-12-30** | The token is never shown or copied |
| D-022 | Installing, updating, widening the zone and signing in to Claude stay in the host's terminal. Office will not include a terminal | **Agreed 2026-12-30** | They would turn a web intrusion into control of the user account. Remote access goes through SSH on a private network |
| D-023 | The private site is called Dev Office, keeps the cockpit design and is written in English. It shows real work and its buttons respond without reloading | **Agreed 2026-12-30** | The owner tried a full redesign and preferred this one. Planning screens stay empty until they can hold real records |
| D-024 | Each project has its own agents, each with the model and effort its work needs. An agent may also be shared by every project | **Agreed 2026-12-30** | The goal is to spend tokens according to the task. Agents hand over short notes instead of holding conversations (D-026) |
| D-025 | The owner sets a maximum for the 5-hour and weekly counters of each account. At the maximum, requests wait. Without a reading, they wait too | **Requested 2026-12-30, pending review** | The runner reads `/usage` from the official program, which calls no model. That report is marked experimental, so an update could stop it |
| D-026 | Several agents can take turns on one request. The owner approves the agents, their order and the most tokens before it starts. Each one leaves a note of about 1,200 characters and the last one answers. At most four turns, all read-only | **Requested 2026-12-30, pending review** | Office passes the notes with ordinary code, so the exchange costs no tokens of its own. The maximum is checked between turns: the agent at work can go over it |
| D-027 | Each project has a project manager and departments. The owner writes to the manager, which answers, asks or passes the request to a department. Its head answers, asks the owner, or hires specialists for one task each. At most three hires and three questions per request, all read-only | **Requested 2026-12-31, pending review** | The owner should not have to create or pick every agent. The models only choose among what Office offers. Code checks the choice, the limits and the owner's permission |
| D-028 | Each project keeps a notebook: what the owner answered, what was decided, and a line about each file that was read | **Requested 2026-12-31, pending review** | Agents were reading the same files again minutes later. A line is only used while Git says that file has not changed, which costs no tokens |
| D-029 | Answers are shown as Markdown, with tables and code. `markdown-it-py` converts them and `nh3` removes anything that is not on a short list of tags | **Requested 2026-12-31, pending review** | `bleach` is no longer maintained. Images and links that are not http or https are left out |
| D-030 | See the branches and history of each project in Office, and return to an earlier state from there | **Seeing: requested 2026-12-31, pending review. Going back: proposed** | Requested by the owner. Seeing comes first, because it changes nothing. Going back would add a new commit or a branch, never delete history, and would be the first write to a project (D-012, D-016) |
| D-031 | A New project button in Office: start a project with Git inside one projects folder, or link one that already exists on the server | **Requested 2026-12-31, pending review.** Bringing one from GitHub and a Start Git button: proposed | The host names the projects folder and where existing ones may be found, so Office cannot widen the zone (D-015). Office sends a name chosen from a list, never a path, and needs a fresh code. These are the first writes by the runner: a new folder or a link, never a change to an existing project |
| D-032 | Each project keeps its goals, acceptance criteria and decisions in Office, and requests can belong to a goal. The owner marks each criterion as met | **Requested 2026-12-31, pending review** | Agents receive only the goal they work for. The manager also receives one line about each of the others |
| D-033 | Remove the agent API, its messages and its screenshots, and the empty planning screens | **Requested 2026-12-31, pending review** | It let agents outside Office connect to it. Agents now work inside. It was switched off and its tables were empty |
| D-034 | Agents can move from one account to another of the same server, also between providers. Each one takes the model of the same level | **Requested 2026-12-31, pending review** | The owner moves them. Office never changes account by itself when one reaches its maximum |
| D-035 | Notices on the owner's devices when a project needs them, through Web Push, with a sound for each project | **Requested 2026-12-31, pending review** | They go through the browser maker's service, encrypted, and never carry the content of a request. On iPhone the site has to be on the Home Screen |
| D-036 | Only what the owner answers or writes down is a decision. A department can only propose or ask | **Requested 2026-12-31, pending review** | In the first round of the practice project, a department saved a decision nobody had taken |
| D-037 | See and open the files of a project from Office. Later, change them on a branch of their own, with a commit that can be undone | **Proposed 2026-12-31** | Asked by the owner. Only what is in Git, never ignored files. Editing in place could break a site that runs from that folder, so it waits for G3 and G4 |
| D-038 | Secrets of a project that agents can use without seeing them | **Proposed 2026-12-31** | Asked by the owner. What an agent reads reaches its provider, so it would only know the name. The value would stay on the server, be given to the tests when they run and be removed from the results. Test keys only. Of no use until agents can run something |
| D-039 | Each agent can have a photo, shown wherever it works or writes to the owner, notices included | **Requested 2026-12-31, pending review** | The site makes a small square of its own and drops the original, with its place and date. It lives in the database, so the daily copy includes it |
| D-040 | Create an agent's photo from a description, as well as uploading one | **Proposed 2026-12-31** | Asked by the owner. Only ChatGPT accounts can create pictures, and one uses the plan's limits [3 to 5 times faster](https://developers.openai.com/codex/cli/features.md) than text. The description would go straight to the generator, because an agent in between only adds cost. The runner would have to bring one picture out of the sandbox, checked like an uploaded one |
| D-041 | One version number for Office and its runner, with a tag and a changelog entry for each deployment | **Requested 2026-12-31, pending review** | 1.0.0 will be the MVP. The versions already used got their tags afterwards, from the commits that were deployed |

## How to change a decision

Open a **Decision Issue** with context, options, risks, recommendation and explicit owner approval. If accepted, update this table via PR with date and a link to the Issue. This register should never silently upgrade **Proposed** to **Agreed**.

Decisions may be revised when new evidence arises. A change to permissions, operating model, cloud access or scope must also update [security](SECURITY.md) and the [PDD](PDD.md).

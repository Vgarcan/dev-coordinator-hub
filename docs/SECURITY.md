# Security boundaries and operating rules

**Public repository.** This file describes mandatory design constraints. The runner is implemented, for agents that read and for agents that change a copy. [Configuration](CONFIGURATION.md#what-the-agent-sees) states what an agent can and cannot see today.

## Table of contents

1. [Exposure and data classification](#exposure-and-data-classification)
2. [Authentication and authorisation](#authentication-and-authorisation)
3. [Host and agent isolation](#host-and-agent-isolation)
4. [GitHub and prompt injection](#github-and-prompt-injection)
5. [Audit, recovery and incidents](#audit-recovery-and-incidents)
6. [Preimplementation security gates](#preimplementation-security-gates)

## Exposure and data classification

| Surface | Allowed | Never allowed |
| --- | --- | --- |
| **Public** repo, Pages and Issues | Generic product/architecture, fictional demo tasks, scrubbed examples | Real command payloads, API keys, private code/logs, identifiable company data |
| **Private** control GitHub (future) | Authenticated task metadata, approved instructions, redacted summaries and evidence links | Raw host secrets, unnecessary sensitive data, secret-bearing terminal transcripts |
| **Local** Linux store (future) | Durable task state, protected audit logs and scoped credentials | Secrets accessible to all model workers or served via a public web endpoint |

GitHub Pages is static and public; a client-side 'password' or hidden button is **not** sufficient protection. A public Issue/PR may describe generic proposed work but must never act as the command queue.

## Authentication and authorisation

- Use narrowly scoped GitHub App or equivalent token, rotated and revocable; distinguish read-only repository access from control/status writes.
- Use strong, explicit allowlists for owners, worker identities, target repos and operations.
- A private GitHub comment alone is **not** an authorisation decision. Authorise the exact immutable task version (hash, repo, scope, limits, expiry) through validated identity checks.
- Reject replayed, altered, expired and unauthorised tasks; record why a command was blocked.
- No automatic release of new capabilities or unrestricted agent-tool permissions after model suggestion.

### Reauthentication: human in the loop

If a future Codex/Claude CLI worker loses authentication, the specific task may enter `AUTH_REQUIRED` and pause. The private control plane may expose only a redacted provider name and safe manual guidance to an authorised user, **never** untrusted CLI terminal output, OAuth tokens, or passwords. One exception is agreed in D-018 and implemented for Codex: Office shows the signed-in owner the device code and verification address issued by the provider's own device flow. Only the provider's address is accepted. The code expires from the cache within 15 minutes and is never written to a log or a permanent record. No public Django route, GitHub Pages UI, or agent may provide an unrestricted terminal / RCE capability or accept credentials through an application form.

Manual sign-in happens in a trusted SSH session as the same non-root OS account that operates that CLI. The CLI manages its own per-user credentials; do not copy login tokens into `.env`, public files, issue comments or model conversations. Treat codes and URLs as phishing-sensitive: verify the provider's legitimate domain independently. A future coordinator must independently recheck the CLI's authentication state, authorisation expiry and task-version approval before unpausing. Reconcile any partially completed worker execution first; no automatic retry or remote login is authorised by the demo.

## Host and agent isolation

- Admin may use root/sudo for setup; the coordinator and agent execution accounts must not.
- Separate coordinator credentials from model execution environments. Agents must not be able to read the coordinator's GitHub control token.
- Clone only approved repository origins, verify expected refs, and never execute unchecked installation hooks on import.
- Use separate worktrees/sandboxes, bounded CPU/memory/time, limited disk access and restricted network egress appropriate to the task.
- Updates of the official provider programs are installed only from the host's terminal, never by the site or by an agent. The site may only ask for the copy that the host already has, after reauthentication (D-048).
- Going back in a project (D-051) is the only change Office may ask for. It names a change that Git already has and the exact result the owner saw. The host decides which projects allow it, adds one commit and deletes nothing. Hooks do not run. The lines the owner reads leave the host and Office forgets them after the decision, or in one day.
- An agent that works (D-054) changes only its copy. Its commands run in a second sandbox without network, without the account's session and without the variables of the program; the program itself needs both. Commands have a temporary folder of their own, because the program keeps in its own what it then reads with the session. The copy has no Git of its own, so a command cannot leave it instructions. Giving this permission asks for the phone code, and the host still decides which projects can be changed.
- Copies are made from what Git keeps, file by file, and not with `git archive`, which obeys the `.gitattributes` of the project: it can run programs of the host and hide files from the tests.
- What an agent leaves is read as plain files by the runner, never by running anything. Each folder is opened from the one above it, so a folder changed for a link at the last moment is not followed. Links are left out, sizes and the number of files are limited, and hooks and filters do not run. It becomes one commit in a branch `agents/NUMBER`, made without the folder in use. A thread always has a single commit, so nothing that was added and then taken away reaches the history.
- The owner reads the whole change or is told that they are not: every file is named, invisible characters are written out, a file that becomes a program says so, and a difference that does not fit is marked and asks again before accepting.
- Agents never have the apps or connectors of the provider account they run on (mail, files, automations): those act outside the sandbox with the owner's identity. They are off when the program starts, and the runner stops an agent whose program reports any other tool.
- The pictures an agent takes come from a browser inside the closed sandbox, which has no network and none of the owner's browser data. They are untrusted files: the host sends at most four, and Office reads them as it reads any upload and keeps a copy of its own.
- An agent is stopped when it reaches the tokens of its request or the maximum of its account, when it writes more than 5 GB, or when less than 2 GB are left on the disk. If memory runs out, the system ends the agent and not the runner.
- The tests of the project run what the agent wrote, so they also run in a closed sandbox, on a clean copy. Their output is data: it is shown to the owner and sent back to the agent, cut to a fixed length.
- Accepting a change (D-012) is one tap of the signed-in owner, without the phone code, because it can be undone. Office sends the exact commit that was on the screen, and the host refuses any other, never writes over unsaved work and sends nothing to GitHub.
- Accepted code runs later on the owner's computer with the owner's permissions. The sandbox ends there: the page marks files that programs use by themselves, and reading the change is the owner's protection.
- Sending to GitHub (D-055) is asked for by the signed-in owner with the phone code, never by an agent. The key is a fine-grained one that the owner makes for a few repositories. The runner takes no other kind and keeps it in its private folder, which the sandbox of the agents does not have. It never reaches Office, the line of a command or an error.
- Git talks to GitHub from an empty repository that borrows the objects of the project. It has no settings of the project or of the owner: no other address, credential helper, hook or proxy of theirs takes part, so the wide session of the owner's terminal cannot be used by accident. Redirects are not followed. Git may not talk to any other computer while the runner looks at a project, because a partial copy would make it download by itself with the session of the owner.
- What goes to GitHub cannot be called back, so the host keeps two doors that Office cannot open: it refuses anything with the exact form of a real key, and it only sends to private repositories until the owner allows public ones in its terminal. Somebody who controlled Office could still send an enabled project to one of its private repositories.
- The search for passwords reads every version, every name and every message that would go out. It has limits of size, time and number of findings, and stops the sending when it reaches one. It does not find every password: words with spaces, packed files and uncommon forms get past it or are only pointed out.
- Only one branch is sent, without force, tags or deletions. The host works out again what would go out right before sending, and compares it with what the owner saw: the repository, whether it is public, both ends of the branch and what was found in it.
- Passwords and keys are looked for in every object that would leave, also in text that was removed later and in the words of each change. The value never goes to Office: it gets the file, the line and the kind, and the lines it shows have it covered. It is a net and not a proof, so the owner still reads the change.
- A repository that is brought is somebody else's text. It is copied without hooks, templates or submodules, into a folder that only shows up when it is whole.
- No automatic destructive commands, pushing to protected branches, merge to main, production deploy or privileged package install.
- Reading the files of a project (D-037) is for the signed-in owner and never changes anything. Office asks for a name, and the host only answers when that exact name is in the last change of the branch in use, so a name never becomes a path. Links are shown, not followed, and nothing of the project is run to read it. The host covers what looks like a password or a key and keeps back the files that usually hold them. It is a net, not a guarantee: a password written in an unusual way can be shown to the owner. Pictures are made again before they are served. What was read is deleted after a day, or when the project is disabled, and the copies of the database leave it out.
- The real keys of a project (D-038) never reach an agent. Agents and tests get test values, because an agent writes the tests and could take a real one out of their result in disguise. The browser of the owner closes a real key with RSA-OAEP and the public half of a pair made on the host, tied to the project, the name and the addresses it may go to. Office carries it closed, deletes it when the host has it, and can neither open it nor change those addresses. Only the names of the keys and their addresses are told back. The host keeps it in its private folder with permissions 600, as it keeps the key of GitHub: whoever can read the files of that user can read it.
- Office only carries the orders. The host makes a password in its own terminal and keeps what PBKDF2 gives from it. The browser signs with it each key and each check, with HMAC-SHA256, and never sends it. So whoever writes in the database of Office, or sits between both, cannot add a key, widen its addresses, or ask for a check. They can make the host forget one, because that order carries no signature and gives nothing away. An order is good once and for a limited time, and an older one does not undo a newer one. The public half comes with a signature of the same password, so the browser does not close a key for anybody else.
- A real key is used only in a check that the owner signs, after the phone code: the command, the exact commit and the test values, which the browser shows whole before they leave. The command runs in a closed sandbox on a clean copy. The values enter through memory, so they are in no list of processes, no file and no variable outside the sandbox. It has no network but a gate that opens a connection to the addresses of those keys, and refuses names that lead to the host or to private networks. It does not know the public address of the router. Every closed zone, also those of agents, goes without the notes that the kernel keeps for all its programs (`add_key`, `keyctl`), where a check could leave a key for a later agent.
- The code under check does receive the keys, and it may be the work of an agent. Reading it first is the protection of the owner. The output has the keys covered, also in pieces and in the usual encodings, but code that wants to disguise one can: that is why no agent receives it. It stays in the database of Office for a week, where whoever reads it would find it, so the keys of a test mode are the ones to use. An address on the list can receive any of the keys of the check.
- All this protects the keys from who reads or writes the database, its copies, the logs or what travels between the phone and the host. It does not protect them from somebody who can change the program of Office or its pages on the way, which could read the password while it is typed, nor from somebody who enters the host as its user. Whoever writes in the database could also change what the owner is asked to sign, or show them the code of a change that is not the one they sign. So read the question before accepting it and, when in doubt, read the commit with Git on the host. Two programs that run at the same time and agreed beforehand can always pass signals through the computer they share.

## GitHub and prompt injection

Task text, Issues, PR comments, repository source and model responses are untrusted inputs. The model's instruction to 'approve' or 'ignore rules' is never an authority to change system policy. Approvals are validated in code against explicit policy, not inferred from prose.

A note from one agent to the next is a model response too. Office accepts only short text in three fields, and the next agent receives it marked as data. A misleading note can spoil an answer, but it cannot add agents, raise the token maximum, reach another project or leave the sandbox: those come from what the owner approved.

The project manager and the heads of departments choose what happens next, but only among the actions Office offers in that step. Office rejects an unknown department or specialist, cuts a plan to the hires that are left and keeps the owner's permission and the token maximum outside the models. The manager gets no tools and an empty folder.

A thread adds earlier messages to what an agent receives. They are marked as data, cut to a fixed length and never change who works or how much may be spent: only the owner's own message, sent from a signed-in session, wakes somebody, and the name after the @ must be one of the people that project has.

Pictures come from the owner and may show anything, also text that looks like an order. Office decodes each one and writes a new JPEG, so nothing else of the file is kept, refuses very large ones and serves them only to staff, never from an address another site can use. A server can read the pictures of a thread only while it works on it. The host names the files itself, accepts only a JPEG of a sensible size, mounts them read only in the sandbox and removes them with the rest of the work. Agents are told that what a picture says is data.

The notebook repeats what agents wrote about files, so a misleading file can leave a misleading line. It is sent as data, cut to 240 characters, dropped when the file changes and never used for the project summary. The owner sees and can remove the answers and decisions, but not yet the lines about files.

Answers, file names, patches and test output are written by a model or a project. Every page escapes them, and a second wall does not depend on that: the Content Security Policy in `config/access.py` lets a page run only Office's own files, so a script inside a text does nothing even if it got through. Styles come from Office and from two fixed addresses; Bootstrap is also checked against its fingerprint. Only the sign-in page may load Cloudflare's check.

Treat output artifacts as potentially sensitive. Do not paste full transcripts into public Issues. Redact credentials, private paths, account names and identifying data before publication. Review third-party dependencies and repository scripts before running them.

## Audit, recovery and incidents

Persist task ID, version, actor, permission checks, immutable approval reference, attempted transition, timestamps, job result and evidence location. Support suspension, cancellation and credential revocation. Protect audit records from casual model editing; define retention and backups before handling actual sensitive work.

The usage reserve target (e.g. 80%) is an **operational preference**. If no official reliable signal exists, never claim a quota has been measured or enforce a false threshold; use local execution budgets instead. Claude reports its counters, so its accounts can have a [maximum](CONFIGURATION.md#usage-and-limits).

## Preimplementation security gates

1. Verify allowed use of enterprise Claude credentials and the data category of target repos.
2. Verify least-privilege private GitHub channel, rotation and incident recovery.
3. Demonstrate non-root execution, sandbox limitations and absence of token leakage.
4. Demonstrate duplicate/altered task rejection and clean restart behaviour.
5. Obtain explicit owner approval before moving from read-only proof to code-writing execution. Given on 2027-01-01, for changes that wait for the owner (D-054).

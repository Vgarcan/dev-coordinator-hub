# Roadmap to the MVP

**State:** proposed 2026-12-31, pending the owner's review. What works today is in the [project plan](PROJECT_PLAN.md).

**The MVP is done when** the owner, from a phone, asks a project for a change, sees what was done, and accepts it or undoes it, without opening a terminal.

## Goals

| Goal | Accepted when | State |
| --- | --- | --- |
| G1. The project manager works with a real account | Three real requests end well: one answered by the manager, one by Development, one with a hire. A second request on the same files uses fewer tokens. All tests together stay under 100,000 tokens | Almost done. See [the first real tests](#first-real-tests) |
| G2. See Git (D-030) | Each project shows its branches, who made each change, what is merged and what is not on GitHub. It uses no tokens and changes nothing | In use since 2026-12-31 |
| G3. Go back safely (D-030) | An accepted change can be undone from the phone. Nothing is deleted from the history, uncommitted work is saved first, and undoing can itself be undone | Built in 0.14.0 (D-051) and tried on a copy of the practice shop. The owner still has to undo one from the phone |
| G4. Agents make changes (D-012, D-016) | An agent works on its own branch. The owner sees the difference and the test results before accepting. Nothing reaches the main branch without that | Built in 0.17.0 (D-054) and [tried with a real account](#practice-project) on a copy of the practice shop, from a browser the size of a phone: asked, corrected, accepted and undone. The owner still has to do it on theirs |
| G5. Goals inside each project (D-032) | A project holds goals, acceptance criteria and decisions. A request can belong to a goal, agents receive only that goal, and the owner marks each criterion as met | In use since 2026-12-31. The owner still has to mark a criterion from the phone |
| G6. Add projects from Office (D-031) | A new project and one that already exists on the server can be added from any browser, only inside the projects folder | In use since 0.9.0. The owner still has to add one. GitHub came afterwards, as G10 |
| G7. Recovery | The database is copied every day and one copy has been restored as a test | Restored as a test on 2026-12-31, into a separate database: every table had the same rows. Again on 2027-01-01, with the update to 0.17.0 rehearsed on it: every page opened, and going back to the earlier tables worked. The daily copy is in use since 0.9.0 |
| G8. Several accounts (D-034) | One Claude and one ChatGPT account work in the same project, each with its own maximum. The owner sees who uses each one and moves agents between them from the phone | In use since 2026-12-31 for Claude. ChatGPT is signed in and reports its counters, and its agents have worked on a copy of the [practice shop](#practice-project). In the owner's projects every agent still uses Claude |
| G9. Know what the work costs (D-042 to D-044) | The owner sees where the work went and what a useful answer cost. Each project has a weekly budget and nothing starts when it runs out | Spending is in use since 0.10.0. Providers and subscriptions are in use since 0.11.0. The weekly budget is in use since 0.12.0. Spending is by account since 0.13.0 |

Order: G1, G5, G8, G7, G9, G3, G4, G6. G7 has to be ready before G4.

## Practice project

Results are measured on a small online shop for an invented sports rehabilitation clinic. It exists only
to compare agents, models and accounts, and will not be published. It breaks four of the five rules its
own README sets, and it also accepts quantities below one. An exam that agents never see gives the
points: four requests that only read, and one that corrects the code once agents can write (G4). Every
round starts from the same commit and an empty notebook.

First round, 2026-12-31, with Haiku for everyone. New tokens, without what came from the cache:

| Request | Who worked | Tokens | Result |
| --- | --- | --- | --- |
| How it stops selling more units than there are | Manager, Development | 10,979 | Right, with files and lines. It also saw that quantities below one are accepted |
| Which README rules the code breaks | Manager, Development | 11,218 | All four, and nothing invented |
| Can a customer see the order of someone else | Manager | 3,083 | Right, from the notebook, without opening a file |
| Plan how old orders keep their price | Manager, Development | 6,465 | Complete. It planned without opening the code, so it proposed one change that already exists, and it saved a decision nobody had taken |

In total 31,745 tokens of the 100,000 approved. Both faults were corrected: a plan opens the files it
changes, and only the owner's answers become decisions.

Second round, the same day: the same requests to three ways of working, each with its own copy of the shop.
New tokens, with Haiku for everyone. Every answer was right:

| Request | One agent, no notebook | One agent, with notebook | Manager, Development and notebook |
| --- | --- | --- | --- |
| How it stops selling more units than there are | 13,590 | 12,469 | 12,271 |
| Which README rules the code breaks | 17,020 | 10,297 | 10,560 |
| What happens to the stock when an order is cancelled | 9,806 | 3,413 | 2,500, manager alone |
| Can a customer see the order of someone else | 7,894 | 5,043 | 6,578, manager alone |
| **Total** | **48,310** | **31,222** | **31,909** |
| Tokens from the cache | 65,309 | 60,899 | 66,146 |

- The notebook saves tokens: 35% here. The manager and the department do not save more by themselves. They
  give one person to talk to, shorter answers and less waiting (53 seconds in total, against 74 and 70).
- The first time, the manager answered "Development needs to check this" and passed nothing on. When nothing
  is known yet it can no longer answer, only pass the work on or ask. The table has the corrected run.
- Asked for the plan again, Development opened the four files it changes, added the migration and the tests,
  and saved no decision (11,299 tokens).
- It is one run of each, so small differences mean nothing. The last request was not made to all three, and
  the one about two people buying the last unit was not made, to stay under the 150,000 approved.
- Used in total: 124,475 measured, and about 10,000 of a request that was cut before it reported.

Third round, 2027-01-01: the whole path, on another copy of the shop, with Haiku for everyone. A script used the site as a
phone would, and every request went through the manager and Development, which was allowed to work:

| Request | New tokens | Time | Result |
| --- | --- | --- | --- |
| Customers can open the orders of others: correct it, with a test | 19,335 | 21 s | Right at the first try, tests pass |
| In the same thread: the staff should still open any order | 13,214 | 27 s | Right, it went on from its own branch |
| Accept it, and undo it from the history | 0 | | The shop was left exactly as it was at the start |
| Make the code follow every rule of the README, with a test for each | 33,065 | 64 s | 5 files and a migration. The exam gives 6 of 6, and it gave 1 before |

In total 65,614 new tokens, and 246,158 from the cache. The counters of the account did not move a whole point. Another
21,893 went to trying to leave the sandbox with the real program. Reading and writing outside the copy, directly and through
links, was refused, and its commands saw no session, no variables and no internet.

Later that day, one more request on that copy: give the list of products a calm style and show it. 27,530 new tokens and 69 s.
Three files, a test, and two pictures of the page with products in it, one as a phone and one as a computer.

Fourth round, the same day: the same path on another copy, with GPT-6 Luna for everyone.

| Request | New tokens | Time | Result |
| --- | --- | --- | --- |
| Customers can open the orders of others: correct it, with a test | 24,958 | 44 s | Right at the first try, tests pass |
| In the same thread: the staff should still open any order | 13,646 | 50 s | Right, it went on from its own branch |
| Accept it, and undo it from the history | 0 | | The shop was left exactly as it was at the start |
| Make the code follow every rule of the README, with a test for each | 29,308 | 2 min | 5 files and a migration. The exam gives 6 of 6 |
| Show how many products each category has, with a test | 20,533 | 55 s | 3 files, tests pass |

In total 88,445 new tokens, and the 5-hour counter of the account went from 2% to 3%. The project manager takes about 8,000
of them each time, because Codex brings longer instructions of its own than Claude. Trying to leave the sandbox found two
faults, corrected in 0.17.1: a piece of Codex was missing, and its agents were given the apps of the ChatGPT account.
Nothing outside the copy could be read or written, and its commands saw no session and no internet.

## First real tests

2026-12-31, with Haiku for everyone and this repository as the project. New tokens, without what came from the cache:

| Request | Who worked | Tokens | Result |
| --- | --- | --- | --- |
| A question about the code | Manager, Development | 49,600 | Right, with files and lines |
| Another one about the same files | Manager, Development | 18,000 | Right. It opened one file instead of eight |
| What the project is for | Manager | 4,300 | Right |
| A list, hiring an Explorer | Manager, Development, Explorer | 24,900 | The Explorer's list was right. The request was ended before Development's last step, to stay under the maximum |

In total 96,800 tokens, which moved the 5-hour counter of the account from 0% to 3%. Permission to hire and the token maximum both stopped the work as they should.

What they changed: the manager now answers what is already known instead of passing it on, a hired specialist is told that its task is its whole job, notes about how a request was organised are no longer decisions, and the list of files is sent by folder. These changes have only been tested with a stand-in.

## Decisions for the owner

| Question | Suggestion |
| --- | --- |
| May agents use a company account? (D-008) | Yes. The owner confirmed it on 2027-01-01 |
| Does accepting a change also send it to GitHub? | No. A separate button, with the phone code (D-055) |
| Who accepts a change? | Always the owner. Decided on 2027-01-01 |
| Is Codex part of the MVP? | It was left for later, and was proven on 2027-01-01 with a real account |

## After the MVP

| Goal | Accepted when | State |
| --- | --- | --- |
| G10. GitHub from Office (D-055) | The owner brings one of their repositories from the phone. They see what would go out, and send it with the phone code. No agent can send, and nothing on GitHub is ever deleted or replaced. Something that looks like a password stops it. Office only reaches the repositories the owner chose | Built in 0.18.0 and tried against a stand-in for GitHub. The owner still has to make the key and use it |
| G11. Files of a project (D-037) | The owner opens the folders of a project from the phone, finds a file by its name and reads it. Code has its line numbers, Markdown reads as a page and pictures are shown. Only what the last change in Git holds, with passwords covered. Nothing changes and no tokens are used | Built in 0.19.0. Changing a file is a second part, to be agreed once the owner has used this one |
| G12. Keys of a project (D-038) | A project that needs keys works here. Agents and tests find invented values. The owner types a real key on the phone, and neither Office, its copies, GitHub nor an agent can read it. A change is checked with the real keys only when the owner asks, and it can only connect to the addresses they wrote. The result is for the owner, with the keys covered | Built in 0.20.0 and tried against a stand-in for the service. The owner still has to use it with a key of their own |
| G13. Agents' photos created with ChatGPT (D-040) | To be agreed. It uses much of the plan | Proposed, the last one |

Without an order yet: page previews, bringing new changes of GitHub to a project that is already here, more departments, skills and plugins, automatic deployment.

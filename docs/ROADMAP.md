# Roadmap to the MVP

**State:** proposed 2026-12-31, pending the owner's review. What works today is in the [project plan](PROJECT_PLAN.md).

**The MVP is done when** the owner, from a phone, asks a project for a change, sees what was done, and accepts it or undoes it, without opening a terminal.

## Goals

| Goal | Accepted when | State |
| --- | --- | --- |
| G1. The project manager works with a real account | Three real requests end well: one answered by the manager, one by Development, one with a hire. A second request on the same files uses fewer tokens. All tests together stay under 100,000 tokens | Almost done. See [the first real tests](#first-real-tests) |
| G2. See Git (D-030) | Each project shows its branches, who made each change, what is merged and what is not on GitHub. It uses no tokens and changes nothing | In use since 2026-12-31 |
| G3. Go back safely (D-030) | An accepted change can be undone from the phone. Nothing is deleted from the history, uncommitted work is saved first, and undoing can itself be undone | Not started |
| G4. Agents make changes (D-012, D-016) | An agent works on its own branch. The owner sees the difference and the test results before accepting. Nothing reaches the main branch without that | Not started |
| G5. Goals inside each project (D-032) | A project holds goals, acceptance criteria and decisions. A request can belong to a goal, agents receive only that goal, and the owner marks each criterion as met | In use since 2026-12-31. The owner still has to mark a criterion from the phone |
| G6. Add projects from Office (D-031) | An empty project and one from GitHub can be added from the phone, only inside allowed folders | Not started |
| G7. Recovery | The database is copied every day and one copy has been restored as a test | Copies are made by hand before each deployment |
| G8. Several accounts (D-034) | One Claude and one ChatGPT account work in the same project, each with its own maximum. The owner sees who uses each one and moves agents between them from the phone | In use since 2026-12-31 for Claude. ChatGPT needs a real sign-in |

Order: G1, G5, G8, G7, G3, G4, G6. G7 has to be ready before G4.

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

In total 31,745 tokens of the 100,000 approved. To improve: a plan should open the files it changes, and
only the owner's answers should become decisions.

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
| May agents use a company account? (D-008) | Ask the organisation. Personal projects only until then |
| Does accepting a change also send it to GitHub? | No. A separate button |
| Who accepts a change? | Always the owner during the MVP |
| Is Codex part of the MVP? | No. Prove it afterwards with a real account |

## After the MVP

Page previews, photos for agents, alerts, more departments, skills and plugins, automatic deployment.

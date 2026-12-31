# Roadmap to the MVP

**State:** proposed 2026-12-31, pending the owner's review. What works today is in the [project plan](PROJECT_PLAN.md).

**The MVP is done when** the owner, from a phone, asks a project for a change, sees what was done, and accepts it or undoes it, without opening a terminal.

## Goals

| Goal | Accepted when | State |
| --- | --- | --- |
| G1. The project manager works with a real account | Three real requests end well: one answered by the manager, one by Development, one with a hire. A second request on the same files uses fewer tokens. All tests together stay under 100,000 tokens | Built and deployed. Real tests pending |
| G2. See Git (D-030) | Each project shows its branches, who made each change, what is merged and what is not on GitHub. It uses no tokens and changes nothing | Not started |
| G3. Go back safely (D-030) | An accepted change can be undone from the phone. Nothing is deleted from the history, uncommitted work is saved first, and undoing can itself be undone | Not started |
| G4. Agents make changes (D-012, D-016) | An agent works on its own branch. The owner sees the difference and the test results before accepting. Nothing reaches the main branch without that | Not started |
| G5. Goals inside each project (D-032) | A project holds goals, acceptance criteria and decisions. A request can belong to a goal, agents receive only that goal, and the owner marks each criterion as met | Not started |
| G6. Add projects from Office (D-031) | An empty project and one from GitHub can be added from the phone, only inside allowed folders | Not started |
| G7. Recovery | The database is copied every day and one copy has been restored as a test | Copies are made by hand before each deployment |

Order: G1, G2, G3, G4, G5, G6. G7 has to be ready before G4.

## Decisions for the owner

| Question | Suggestion |
| --- | --- |
| May agents use a company account? (D-008) | Ask the organisation. Personal projects only until then |
| Does accepting a change also send it to GitHub? | No. A separate button |
| Who accepts a change? | Always the owner during the MVP |
| Is Codex part of the MVP? | No. Prove it afterwards with a real account |

## After the MVP

Page previews, photos for agents, alerts, more departments, skills and plugins, automatic deployment.

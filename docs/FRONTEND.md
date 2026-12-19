# Project cockpit

## Table of contents

1. [Workspace](#workspace)
2. [Rendering and navigation](#rendering-and-navigation)
3. [Responsive behaviour](#responsive-behaviour)
4. [Trust boundaries](#trust-boundaries)
5. [Verification](#verification)

## Workspace

The cockpit opens nine destinations from a shared project selector. The two panels below surface work needing attention and recent example activity. The top bar offers workspace search (Ctrl/Cmd + K), theme selection and a menu with all destinations.

| Area | Destinations | Use |
| --- | --- | --- |
| Planning | Projects, User stories, Sprints | Choose a project, read acceptance criteria and inspect sprint progress or the unassigned backlog |
| Delivery | Work items, Board, Repositories | Search and filter work, switch between list and board, inspect repository context |
| Coordination | Threads, Agents, Agent API | Follow task discussions, explore proposed roles and read the integration guide |

A story has one project and at most one sprint within that project. A sprint counts a story as complete when it has at least one work item and all its work items are done. The board counts individual items. The attention panel groups reviews, blocked work, authentication, approval waits and failures.

Try [Design System](https://vgarcan.github.io/dev-coordinator-hub/#overview?project=ui) → User stories → US-124 → View sprint → US-124 → DEMO-003 → Related conversations. Select Backlog in User stories for US-127. These are synthetic examples.

## Rendering and navigation

- The shared catalogue in `backend/dashboard/static/dashboard/data/workspace.json` supplies examples and the three module groups. Django reads it through `dashboard/catalogue.py`. Keep every story, sprint, task and thread identifier unique in its collection.
- Django uses `backend/templates/base.html`, shared partials and app templates. The server renders GET routes, filters, details and links even with JavaScript disabled. Bootstrap and the upstream Glassmorphism Pro stylesheet load before the local styles. No upstream theme files are copied.
- `navigation.js` uses Fetch on allowlisted same-origin GET destinations. It cancels stale requests, imports the new main content, updates project links and active navigation, supports browser history and follows authentication redirects as ordinary full-page loads.
- Pages uses `index.html` and `demo.js` with relative local assets. A single GET loads the JSON catalogue. Hash routes preserve project scope and filters under the GitHub Pages repository prefix, including on refresh. Serve over HTTP for local preview.
- Both use `app.css`, the SVGs in `icons.js` and the shared `workspace.js` behaviour for dialogs, keyboard control, search, the decorative contour drawing and local theme preference.

## Responsive behaviour

Wide layouts show three columns of labelled buttons with contextual counts. At 860 px and below, the bottom bar provides persistent Cockpit, Work, Threads and Agents links. At 720 px and below each group occupies one row of three buttons. At 520 px and below details open as a bottom sheet. The board reflows from four columns to two and then one.

The default light theme uses pine, slate and ochre accents on an off-white background. The alternate dark palette follows the same grouping. Labels identify destinations independently of icon or colour. Native dialogs support Escape and restore focus. Motion follows the reduced-motion preference.

## Trust boundaries

All public records are fictional. The staff-only Django inventory is independent of the selected demo project. Its permission check runs on the server. The cockpit never requests credentials or private integration messages. [Agent API v1](AGENT_API.md) is a separate opt-in Django interface for test clients. A message cannot approve or trigger work.

Related work includes #6, #12, #13, NFR-UX-01 and NFR-UX-02. The UI and messaging prototype explore part of FR-11 and D-010. A live private forum, authenticated audit viewer and worker remain future work.

## Verification

Run from the repository root in a disposable environment with Python, Node and Google Chrome installed.

```sh
python -m pip install -r backend/requirements.txt
python -m pip install playwright
(cd backend && python -m unittest discover -s scripts -p 'test_*.py')
node --test backend/scripts/*.cjs
python backend/scripts/verify.py --full
python backend/scripts/check_browser.py
```

The Workspace checks workflow runs these commands on pull requests and main. Browser checks use loopback servers for the Pages project prefix and Django. They exercise navigation, responsive overflow, dialogs, theme, project changes, history, search and the anonymous staff redirect with third-party CSS blocked. These checks cover Chrome emulation. Physical-device, assistive-technology and other browser validation remain separate.

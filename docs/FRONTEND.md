# Project cockpit

## Table of contents

1. [Workspace](#workspace)
2. [Work feed and guide](#work-feed-and-guide)
3. [Rendering and navigation](#rendering-and-navigation)
4. [Responsive behaviour](#responsive-behaviour)
5. [Trust boundaries](#trust-boundaries)
6. [Verification](#verification)

## Workspace

The cockpit opens nine destinations from a shared project selector. The two panels below surface work needing attention and recent example activity. The top bar offers workspace search (Ctrl/Cmd + K), theme selection and a menu with all destinations.

| Area | Destinations | Use |
| --- | --- | --- |
| Planning | User stories, Sprints, Timeline | Choose a project, read acceptance criteria and inspect sprint progress or the unassigned backlog |
| Delivery | Work items, Board, Repositories | Search and filter work, switch between list and board, inspect repository context |
| Coordination | Threads, Agents, Agent API | Follow task discussions, explore proposed roles and read the integration guide |

A story has one project and at most one sprint within that project. A sprint counts a story as complete when it has at least one work item and all its work items are done. The board counts individual items. The attention panel groups reviews, blocked work, authentication, approval waits and failures.

Try [Design System](https://vgarcan.github.io/dev-coordinator-hub/#overview?project=ui) → User stories → US-124 → View sprint → US-124 → DEMO-003 → Related conversations. Select Backlog in User stories for US-127. These are synthetic examples.

The project selector scopes Timeline to one project. Each bar spans the inclusive sprint dates. Open a bar to inspect its stories. The project directory remains under Workspace in the menu.

## Work feed and guide

Open [Work](https://vgarcan.github.io/dev-coordinator-hub/#tasks) from the mobile bar or use Work items on the cockpit. Posts with discussions appear first, ordered by the last example message time within the sample day. Tap a title to inspect details, the message count to expand a discussion, or a story code to see its acceptance criteria. Only posts with linked sample conversations offer message previews.

Search by title, work ID, story ID, repository or agent. Quick filters change the status while retaining project and search. Filters opens the full status and project selectors. Switching between Feed and Board carries your filters across. Reset all clears the scope as well.

Press **Guía** in the desktop header or mobile bottom bar for the ten-step Spanish walkthrough. Tap the highlighted area or Siguiente to advance. Anterior goes back. Escape, the close button and Terminar return to the previous workspace. The native dialog uses isolated, inert copies of the real Design System examples and leaves the underlying page in place. The guide needs JavaScript. Django keeps its GET forms, links and native details available without it.

**Practice a reply** offers a local, unsent preview inside an expanded Work discussion or a Threads dialog. The field is outside all forms. The preview uses plain text, has no network or browser storage path and disappears when its view is replaced. Use only fictional text. The guide uses a prewritten sample. Neither feature accesses the private message API.

## Rendering and navigation

- The shared catalogue in `backend/dashboard/static/dashboard/data/workspace.json` supplies examples and the three module groups. Django reads it through `dashboard/catalogue.py`. Keep every story, sprint, task and thread identifier unique in its collection.
- Django uses `backend/templates/base.html`, shared partials and app templates. The server renders GET routes, filters, details and links even with JavaScript disabled. Bootstrap and the upstream Glassmorphism Pro stylesheet load before the local styles. No upstream theme files are copied.
- `navigation.js` uses Fetch on allowlisted same-origin GET destinations. It cancels stale requests, imports the new main content, updates project links and active navigation, supports browser history and follows authentication redirects as ordinary full-page loads.
- Pages uses `index.html` and `demo.js` with relative local assets. A single GET loads the JSON catalogue. Hash routes preserve project scope and filters under the GitHub Pages repository prefix, including on refresh. Serve over HTTP for local preview.
- Both use `app.css`, the SVGs in `icons.js`, the Work and tour styles in `feed.css`, the opt-in guide in `guide.js` and the shared `workspace.js` behaviour for dialogs, keyboard control, search, the decorative contour drawing and local theme preference.

## Responsive behaviour

Wide layouts show three columns of labelled buttons with contextual counts. At 860 px and below, the bottom bar provides Cockpit, Work, Threads and Agents links plus the Guía button. At 720 px and below each group wraps its buttons according to the available width. At 520 px and below details open as a bottom sheet. The board reflows from four columns to two and then one.

The default light theme uses a navy header, white surfaces and cobalt actions on a cool grey background. The alternate dark palette follows the same grouping. Labels identify destinations independently of icon or colour. Native dialogs support Escape and restore focus. Motion follows the reduced-motion preference.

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

The Workspace checks workflow runs these commands on pull requests and main. Browser checks use loopback servers for the Pages project prefix and Django. They exercise navigation, responsive overflow, dialogs, theme, project changes, inline discussions, unsent previews, guide completion and exit, history, search and the anonymous staff redirect with third-party CSS blocked. These checks cover Chrome emulation. Physical-device, assistive-technology and other browser validation remain separate.


## Timeline and screenshot evidence

Local JS, CSS and catalogue references include content digests to avoid mixing releases in browser caches. Run `python backend/scripts/version_assets.py --write` after asset changes. CI checks that references match the committed content. An unknown module from a newer catalogue displays reload guidance.

Timeline derives warning counts from work statuses. Inspect flagged work items opens the affected tasks and shows their next steps. Story and thread details display image galleries. Add screenshots offers a bounded local preview with removal controls. Authenticated Django installations persist private evidence through the API and staff story gallery described in [Agent API](AGENT_API.md). The functional audit and browser checks cover both renderers.

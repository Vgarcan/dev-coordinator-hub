# Project cockpit

The same design has two renderers. **Dev Office** is the private Django site and shows real work. The **public demo** on GitHub Pages shows invented records and runs nothing. Everything is in English.

## Table of contents

1. [Workspace](#workspace)
2. [Private site](#private-site)
3. [Work feed and guide](#work-feed-and-guide)
4. [Rendering and navigation](#rendering-and-navigation)
5. [Responsive behaviour](#responsive-behaviour)
6. [Trust boundaries](#trust-boundaries)
7. [Verification](#verification)

## Workspace

The cockpit opens nine destinations from a shared project selector. The two panels below surface what needs attention and recent activity. The top bar offers workspace search (Ctrl/Cmd + K), theme selection and a menu with all destinations.

| Area | Destinations | Use |
| --- | --- | --- |
| Planning | User stories, Sprints, Timeline | Choose a project, read acceptance criteria and inspect sprint progress or the unassigned backlog |
| Delivery | Work items, Board, Repositories (Projects in Dev Office) | Search and filter work, switch between list and board, inspect repository context |
| Coordination | Threads, Agents, Decisions | Follow task discussions, explore proposed roles and read what was agreed |

A story has one project and at most one sprint within that project. A sprint counts a story as complete when it has at least one work item and all its work items are done. The board counts individual items. The attention panel groups reviews, blocked work, authentication, approval waits and failures.

Try [Design System](https://vgarcan.github.io/dev-coordinator-hub/docs/demo.html#overview?project=ui) → User stories → US-124 → View sprint → US-124 → DEMO-003 → Related conversations. Select Backlog in User stories for US-127. These are synthetic examples.

The project selector scopes Timeline to one project. Each bar spans the inclusive sprint dates. Open a bar to inspect its stories. The project directory remains under Workspace in the menu.

## Private site

| Screen | What it shows |
| --- | --- |
| Dashboard | Requests in progress, what only the owner can solve, how much of each plan is used and the latest activity. A new installation shows the next setup step instead |
| Work items, Board | Every request, with filters, search, the answer in place and buttons to stop, repeat or decide |
| Projects | Enabled projects. Each one has its project manager, what waits for the owner, its work, its departments, its notebook and its summary. Agents the owner calls directly are at the end |
| History | The branches of a project in three groups and its latest changes as a timeline. The lines are drawn in `runners/git_history.py` |
| A request | The thread: each message, what every agent did, the plan to approve, the question to answer or the change to accept, and the box to write. Beside it, who works, what is next and what it has used. Lists show it as a single entry |
| Threads | The same conversations, the one that moved last first, with the open one beside the list on a computer |
| Spending | Where the work went, the models side by side, and what each subscription gives |
| Agents, Settings | See [configuration](CONFIGURATION.md) |
| Goals | What is happening in each project, its goals, how many criteria are met and the work done for each one |
| Questions, Decisions | What waits for the owner, what was answered and what every agent has to respect. Both can be filtered by project |
| Timeline | The history of a project. With several projects it asks which one |

Data for these screens comes from `runners/office.py`. What waits for the owner comes from `runners/needs.py`, read once for each page: `{% badge 'place' %}` writes the number of a button or tab, and `needs|lit:thing` says whether a row gets the red edge. A new kind of thing that waits is added there, and nowhere else. The chosen project is in the session (`office.chosen`). `?project=` in an address filters only that page. The words behind the "?" buttons, what to do about each failure and the request ideas are in `runners/glossary.py`.

Django answers every address and form with a full page, so the site works without JavaScript. `navigation.js` makes the same links, filters and buttons respond without reloading:

- It only inserts pages of this workspace. Sign-in, Django Admin and private images open normally.
- Buttons with `data-confirm` explain the consequence and offer Cancel. A form cannot be sent twice.
- Regions with `data-live` refresh every 4 seconds while work is in progress (`data-open`) and every 20 otherwise. A region in use, a hidden tab and an open dialog are left alone. The red numbers, the title and the number on the icon of the installed site change with them, on every page.
- Text in a form stays in the tab until Office accepts it. When the connection drops or the session ends, the page says so.

A thread is drawn by `runners/_thread.html` in both places, from the rows that `runners/threads.py` puts in order. `pictures.js` makes pictures smaller in the browser, shows them before sending and accepts pasted ones. A region that holds chosen pictures is not refreshed until they are sent. What an agent changed is drawn by `_work.html`, and its files by `_files.html`, which going back uses too.

Answers are Markdown from a model, so they are not trusted. `rich`, in `runners/templatetags/office.py`, turns them into HTML and keeps only a short list of tags. HTML written in an answer appears as text, images are left out and only http and https links work.

### Arrangement

A phone has one column. From 861 pixels each page takes one of these shapes, written in `runners.css`:

| Shape | Class | Where |
| --- | --- | --- |
| Menu beside one part at a time | `rn-side` | Settings |
| The work and, beside it, what helps to understand it | `rn-split` | A project, a request, a goal, History, Decisions |
| The list and what is open | `rn-mail` | Threads |
| A table that is one card for each row on a phone (`data-name` is the title of each figure) | `rn-fits` | Subscriptions |
| Cards in columns that are rows on a phone | `rn-cards`, `rn-board`, `rn-two` | Projects, Agents, Goals, Questions |

The tabs of a long page come from `runners/tabs.py`. Each one is an address (`?tab=team`), so it can be saved, survives
a reload and needs no JavaScript. The view only sends the chosen part.

Long lists go through `runners/lists.py`: one page at a time, with the total and a search when it helps. A link to one
item opens the page that holds it. The tests fill the lists with a thousand of each, and check that a page never asks
the database once for each row.

To look at it with invented data, run `python backend/scripts/office_sample.py`. It uses a temporary database and listens only on 127.0.0.1.

## Work feed and guide

This section describes the public demo.

Open [Work](https://vgarcan.github.io/dev-coordinator-hub/docs/demo.html#tasks) from the mobile bar or use Work items on the cockpit. Posts with discussions appear first, ordered by the last example message time within the sample day. Tap a title to inspect details, the message count to expand a discussion, or a story code to see its acceptance criteria. Only posts with linked sample conversations offer message previews.

Search by title, work ID, story ID, repository or agent. Quick filters change the status while retaining project and search. Filters opens the full status and project selectors. Switching between Feed and Board carries your filters across. Reset all clears the scope as well.

Press **Guide** in the desktop header or mobile bottom bar for the ten-step walkthrough. Tap the highlighted area or Next to advance. Back goes back. Escape, the close button and Finish return to the previous workspace. The native dialog uses isolated, inert copies of the real Design System examples and leaves the underlying page in place. The guide needs JavaScript.

**Practice a reply** offers a local, unsent preview inside an expanded Work discussion or a Threads dialog. The field is outside all forms. The preview uses plain text, has no network or browser storage path and disappears when its view is replaced. Use only fictional text. The guide uses a prewritten sample.

## Rendering and navigation

- The shared catalogue in `backend/dashboard/static/dashboard/data/workspace.json` supplies the demo's examples. Django does not read it. Keep every story, sprint, task and thread identifier unique in its collection.
- Django uses `backend/templates/base.html`, shared partials and app templates. The server renders GET routes, filters, details and links even with JavaScript disabled. Bootstrap and the upstream Glassmorphism Pro stylesheet load before the local styles. No upstream theme files are copied.
- Pages serves `docs/demo.html` from the main branch, at `/docs/demo.html`, with `demo.js` and assets found relative to it. There is no page at the root, because the server that runs Office from a checkout hands out its HTML files. A single GET loads the JSON catalogue. Hash routes preserve project scope and filters under the GitHub Pages repository prefix, including on refresh. Serve over HTTP for local preview.
- Both use `app.css`, the SVGs in `icons.js`, the Work styles in `feed.css` and the shared `workspace.js` behaviour for dialogs, keyboard control, search, the decorative contour drawing and local theme preference. Dev Office adds `runners/runners.css`. The demo adds `guide.js`, `evidence.js` and `content.js`.

## Responsive behaviour

Wide layouts show three columns of labelled buttons with contextual counts. At 860 px and below, the demo's bottom bar provides Cockpit, Work, Threads and Agents links plus the Guide button. Dev Office shows Cockpit, Work, Projects, Agents and Settings. At 720 px and below each group wraps its buttons according to the available width. At 520 px and below details open as a bottom sheet. The board reflows from four columns to two and then one.

The default light theme uses a navy header, white surfaces and cobalt actions on a cool grey background. The alternate dark palette follows the same grouping. Labels identify destinations independently of icon or colour. Native dialogs support Escape and restore focus. Motion follows the reduced-motion preference.

## Trust boundaries

All public records are fictional. Every private screen checks staff permission on the server, behind the site-wide [access gate](../backend/ACCESS.md). Text written by agents is escaped before it is formatted. No screen sends a command or a path to a server. Only paired runners can connect from outside, each with its own token (D-021).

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

The Workspace checks workflow runs these commands on pull requests and main, with each browser part in its own job so they run side by side. Browser checks use loopback servers for the Pages project prefix and for Dev Office with invented data, with third-party CSS blocked. The demo half covers navigation, dialogs, theme, previews, guide, history and search. The Dev Office half covers every width from 320 px, filters, saving, stopping, drafts, live updates, a lost connection, agents in turns, an expired session and the site without JavaScript. `DCH_ONLY` runs one part. These checks cover Chrome emulation. Physical-device, assistive-technology and other browser validation remain separate.


## Timeline and screenshot evidence

Local JS, CSS and catalogue references include content digests to avoid mixing releases in browser caches. Run `python backend/scripts/version_assets.py --write` after asset changes. CI checks that references match the committed content. An unknown module from a newer catalogue displays reload guidance.

In the demo, Timeline derives warning counts from work statuses. Inspect flagged work items opens the affected tasks and shows their next steps. Story and thread details display image galleries. Add screenshots offers a bounded local preview with removal controls. Nothing is uploaded.

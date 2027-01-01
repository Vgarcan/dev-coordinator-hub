# Pages of Dev Office

**Dev Office** is the private Django site and shows real work. The **public demo** on GitHub Pages is a copy of its pages with invented data, and runs nothing. Everything is in English.

## Table of contents

1. [Private site](#private-site)
2. [Public demo](#public-demo)
3. [Rendering](#rendering)
4. [Responsive behaviour](#responsive-behaviour)
5. [Trust boundaries](#trust-boundaries)
6. [Verification](#verification)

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

## Public demo

[The demo](https://vgarcan.github.io/dev-coordinator-hub/) shows every page of Dev Office that a link reaches, with the invented data of `office_sample.py`: projects, departments with photos, threads, a change to accept, goals, history, files, keys, a month of spending and the settings. Each page says that it is a demo. Links work as in Office, and a form only says that nothing is saved.

`python backend/scripts/build_demo.py FOLDER` builds it. It starts the sample Office, answers for its server where a page needs it, visits every page and tab that a link reaches and writes each one as a file, all in one folder. Every page is seen from the same moment, because opening a thread would mark it as read. Other filters and later pages of a list lead to a page that says they are not in the demo. The build stops if a page would show anything of the machine that made it.

After each change to main, the Workspace checks workflow builds the demo again and publishes it on GitHub Pages, whose source is GitHub Actions. Nothing of it is kept in the repository. The server that runs Office from a checkout hands out the HTML files of that checkout, so the repository has no page of its own to publish.

## Rendering

- Django uses `backend/templates/base.html`, shared partials and app templates. The server renders GET routes, filters, details and links even with JavaScript disabled. Bootstrap and the upstream Glassmorphism Pro stylesheet load before the local styles. No upstream theme files are copied.
- Pages use `app.css`, the SVGs in `icons.js`, the Work styles in `feed.css`, the shared `workspace.js` behaviour for dialogs, keyboard control, search and local theme preference, and `runners/runners.css`. The demo adds `demo.css` and `demo.js` from `backend/scripts/demo`.

## Responsive behaviour

Wide layouts show three columns of labelled buttons with contextual counts. At 860 px and below the bottom bar shows Dashboard, Work, Projects, Agents and Settings. At 720 px and below each group wraps its buttons according to the available width. At 520 px and below details open as a bottom sheet. The board reflows from four columns to two and then one.

The default light theme uses a navy header, white surfaces and cobalt actions on a cool grey background. The alternate dark palette follows the same grouping. Labels identify destinations independently of icon or colour. Native dialogs support Escape and restore focus. Motion follows the reduced-motion preference.

## Trust boundaries

Everything in the demo is invented. Every private screen checks staff permission on the server, behind the site-wide [access gate](../backend/ACCESS.md). Text written by agents is escaped before it is formatted. No screen sends a command or a path to a server. Only paired runners can connect from outside, each with its own token (D-021).

Related work includes #6, #12, #13, NFR-UX-01 and NFR-UX-02. The UI and messaging prototype explore part of FR-11 and D-010. A live private forum, authenticated audit viewer and worker remain future work.

## Verification

Run from the repository root in a disposable environment with Python, Node and Google Chrome installed.

```sh
python -m pip install -r backend/requirements.txt
python -m pip install playwright
(cd backend && python -m unittest discover -s scripts -p 'test_*.py')
python backend/scripts/verify.py --full
python backend/scripts/check_browser.py
```

The Workspace checks workflow runs these commands on pull requests and main, with each browser part in its own job so they run side by side. Browser checks use loopback servers for Dev Office with invented data and for the demo under the Pages project prefix, with third-party CSS blocked. The demo part builds it, checks that every link leads to one of its files, moves between pages without reloading and sends a form that saves nothing. The Dev Office parts cover every width from 320 px, filters, saving, stopping, drafts, live updates, a lost connection, agents in turns, an expired session and the site without JavaScript. `DCH_ONLY` runs one part. These checks cover Chrome emulation. Physical-device, assistive-technology and other browser validation remain separate.

Local JS and CSS references include content digests to avoid mixing releases in browser caches. Run `python backend/scripts/version_assets.py --write` after asset changes. CI checks that references match the committed content.

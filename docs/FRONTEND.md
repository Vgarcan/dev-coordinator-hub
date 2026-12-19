# Responsive coordination workspace

**Status:** implementation candidate for owner review. Public Pages and local Django use the same visual shell and example source; no live coordinator or messaging backend has been implemented.

## Table of contents

1. [Design intent](#design-intent)
2. [Workspace model](#workspace-model)
3. [Architecture and AJAX](#architecture-and-ajax)
4. [Responsive behaviour](#responsive-behaviour)
5. [Data and security boundaries](#data-and-security-boundaries)
6. [Verification and remaining gates](#verification-and-remaining-gates)

## Design intent

Move from separate editorial screens to a task-oriented central workspace. The owner should immediately see what needs attention, proposed agents, conversations, activity and repository context. Details open in the same context rather than requiring another full page.

This is a UI evolution of the existing Django foundation (Issues #6, #12, #13), supporting NFR-UX-01, NFR-UX-02 and the future FR-11. It does **not** implement FR-01–FR-13 or change the approved trust model. Real persistent forum communication and execution remain outside this UI-only change.

## Workspace model

| Area | Purpose |
|---|---|
| Overview | Attention queue, project counts, task-linked conversation previews, example activity and agent roles |
| Work items | Search by ID/title/repository/agent, filter status/project, switch between compact list and board |
| Conversations | Read example task-linked threads; follow links back to the work item |
| Activity | Read example handoffs linked to work items; not an audit trail |
| Agents | Proposed worker profile details; no connection or discovery |
| Repositories | Django staff-only inventory; public demo fictional projects |
| Security & limits | Explain approval, isolation, private control channel and unknown quota |

Project scope is carried in GET navigation links (Django) or hash parameters (public demo). Work-item/threads links retain the originating project. The real staff inventory is intentionally independent of the fictional project scope. Selecting the project example never implies approval to execute.

## Architecture and AJAX

- `backend/templates/base.html`: persistent Django document, sidebar, top bar, mobile menu and bottom nav, detail dialog, shared assets.
- `backend/templates/partials/`: navigation, topbar, bottom nav and native dialog. Navigation remains accessible without JavaScript.
- `backend/dashboard/templates/dashboard/`: overview and distinct server-rendered views with reusable task, agent, event and thread components.
- `backend/repositories/templates/repositories/`: same shell and reusable record presentation; original staff access and GET filtering preserved.
- `backend/dashboard/static/dashboard/css/app.css`: app-only namespaced styles, responsive layout and dark/light theme; Bootstrap and the original upstream Glassmorphism Pro stylesheet are loaded first. No upstream stylesheet is copied or modified. Semantic theme tokens are consumed with offline fallbacks.
- `workspace.js`: native dialog opened from the existing details record, focus restoration, Escape/backdrop handling, menu disclosure and local theme preference. Without JS, native details expand in place.
- `navigation.js`: progressive enhancement of same-origin allowlisted Django GET links and filters using Fetch. It parses the ordinary server-rendered HTML response and replaces only main content, refreshes nav scope, preserves history, cancels obsolete requests, displays loading/error states and follows authentication redirects as full normal navigations. No router framework and no write API.
- `data/workspace.json`: single, fictional fixture shared by Django and Pages.
- `index.html` and `demo.js`: public demo shell and AJAX load of the fixture. Hash navigation is local presentation state; the public site does not call Django. Deep links and project-scoped navigation remain available after refresh.

The previous public mock's in-memory pseudo-approval, worker enable/disable and change-creation actions are intentionally not presented as operational controls in this version. It is a deterministic read-only review of the coordination experience. A future private task/approval/message API should be designed and validated separately.

## Responsive behaviour

Desktop: persistent left navigation, sticky contextual header, two-column overview and responsive board. Below 820 px, a four-destination bottom navigation bar and header menu replace the sidebar. Project filters stack at narrow widths. The detail dialog becomes a bottom sheet on phones, with native keyboard handling. Both layouts use the same content and routes.

Contrast, touch targets, keyboard focus, 320/390/768/1024/1440 px overflow checks and external CSS availability must be confirmed in a real browser. Source styles aim for 44 px minimum touch controls and reduced-motion support; these are not yet accessibility certification.

## Data and security boundaries

- Public fixture contains only fictional data. No private source or runtime information is copied.
- No live task creation, message sending, execution, approval, authentication or quota measurement is enabled. No credentials, CLI codes or telemetry are accepted by the UI.
- Repository inventory remains guarded server-side by `staff_member_required`; navigation and AJAX cannot grant permission.
- The ajax client does not cache private responses and never embeds redirected admin login pages.
- A displayed example task or a selected example project is not an execution authorisation. Actual messages and approvals must use a future private, identity-validated channel.

## Verification and remaining gates

Executed in the implementation environment:

- `python -m unittest backend.scripts.test_frontend_contract -v` — 7/7 source contracts passed.
- `node --test backend/scripts/test_demo_render.cjs` — 6/6 mock-render/URL-scope checks passed (Node VM, not browser).
- Node syntax checks of all three JS modules, Python compile checks, and Git whitespace check passed.

Django runtime and visual browser checks were **blocked**: the pinned Django dependency could not be installed in the restricted environment; Chromium's executable was absent and the browser could not reach this local server. Existing and added Django tests are included but their runtime results must not be claimed. Run the following on a suitable machine before merging:

```sh
cd backend
python -m pip install -r requirements.txt
# Set required local DJANGO_SECRET_KEY and allowed hosts according to README.
python manage.py check
python manage.py test
python manage.py runserver
```

For the Pages mock, run `python -m http.server 8000` at repository root and open `http://localhost:8000/`. Verify the actual rendered desktop/mobile views, dialogs (including Escape and focus return), navigation/back/forward, loading/error handling, project filtering and staff-only redirects. No merge or deployment is authorised by this documentation.

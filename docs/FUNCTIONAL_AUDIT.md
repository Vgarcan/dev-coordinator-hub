# Functional audit — 19 December 2026

## Table of contents

1. [Findings and corrections](#findings-and-corrections)
2. [Verification](#verification)
3. [Limits](#limits)

## Findings and corrections

| Finding | Evidence | Correction |
| --- | --- | --- |
| Timeline appears with an empty glyph and clicking can fail | Reproduced with the previous JavaScript and current catalogue. The older renderer throws `renderers[state.view] is not a function`. The older glyph map lacks calendar | Fingerprint JS, CSS and JSON by content. CI checks references. Updated renderers show recovery guidance for future unknown modules |
| Sprint warnings give a count without identifying affected tasks | Previous Timeline shows only warning totals | Expand Inspect flagged work items for task ID, state, title, next step and a project-scoped Work link |
| Story and reply evidence contains only text | Previous catalogue and private message schema | Public sample galleries from the current UI audit, local image previews, private persisted screenshots, actor/time/reply traceability and authenticated image delivery |
| Image drafts need explicit limits and clear delivery state | A local demo cannot persist uploads | PNG/JPEG validation, four-image draft limit, removal controls and an explicit unsent/local label. Separate private Django upload entry point |
| Published assets can differ from a previously opened mobile page | Screenshot matches reproduced mixed-release symptoms | Versioned assets plus a fresh page URL on release. Exact phone cache contents remain unverified |

Affected requirements are FR-06, FR-08, FR-11, NFR-SEC-03, NFR-QA-01 and NFR-UX-01. This increment provides UI and optional private evidence storage toward those requirements. The worker/authoritative runtime integration remains future work.

## Verification

- The standard-library suite covers fixture relationships, shared assets, navigation and existing foundation behaviour.
- Node tests cover all public renderers, project/filter propagation, task/thread links, new-module recovery and safe evidence markup.
- Django tests exercise migrations, API permissions, upload validation, normalization, retries, reply ownership, staff permissions, CSRF and public/private isolation.
- `check_browser.py` exercises all cockpit destinations on both the Pages subpath and Django, the guided tutorial, modal focus, keyboard shortcuts, back navigation, light/dark mode and the no-JavaScript planning fallback.
- Browser checks cover viewport widths 320, 360, 390, 768, 1024, 1280 and 1440. The contexts enable mobile/touch behaviour. Image checks follow Timeline → flagged task → reply → story, validate thumbnails, local uploads/removal and confirm previews issue no request.
- CI retains viewport and story screenshots in one `browser-audit-evidence-<part>` artifact for each browser part. Check the PR's Workspace checks run for the final outcome.

Local and CI verification passed 32 standard-library tests, 12 Node tests and 80 Django tests, including migration drift/application checks. Chrome passed both renderers and the no-JavaScript fallback in GitHub Actions. GitGuardian and Sourcery security checks passed on that revision. The local Chrome download was blocked by network access. Follow the PR checks for the final revision.

## Limits

The mixed-release bug is reproduced. Its role on the user's exact device is inferred. Chrome viewport/touch emulation covers layout and interactions. Physical Android WebView, iOS/Safari and assistive-technology testing remain unverified.

The public dataset is fictional. The two embedded Work screenshots come from the successful Chrome audit run on 19 December 2026. The complete cockpit, Timeline and story screenshots are retained as CI artifacts. [Audit run](https://github.com/Vgarcan/dev-coordinator-hub/actions/runs/50492093056). Private Django images live in its database. GitHub Pages has no private backend. Project/sprint/task mutation and automatic agent scheduling remain outside this increment.

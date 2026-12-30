"""Source-level workspace contracts; no Django or browser is needed here."""
import json
from pathlib import Path
import unittest

BACKEND = Path(__file__).resolve().parents[1]
TEMPLATES = BACKEND / "dashboard/templates/dashboard"
SHARED = BACKEND / "templates"
STATIC = BACKEND / "dashboard/static/dashboard"


def source(path):
    return path.read_text(encoding="utf-8")


class WorkspaceSourceTests(unittest.TestCase):
    def test_views_share_shell_and_have_heading(self):
        for name in ("home", "tasks", "conversations", "activity", "governance", "planning", "timeline", "api"):
            with self.subTest(name=name):
                markup = source(TEMPLATES / (name + ".html"))
                self.assertIn("{% extends 'base.html' %}", markup)
                self.assertIn("<h1", markup)

    def test_shared_assets_and_theme_order(self):
        base = source(SHARED / "base.html")
        self.assertLess(base.index("bootstrap.min.css"), base.index("glassmorphism-pro.css"))
        self.assertLess(base.index("glassmorphism-pro.css"), base.index("dashboard/css/app.css"))
        self.assertIn("dashboard/js/navigation.js", base)
        self.assertIn("dashboard/js/workspace.js", base)
        self.assertIn('id="main-content"', base)
        self.assertIn("Skip to main content", base)

    def test_mobile_navigation_and_native_dialog_fallback(self):
        css = source(STATIC / "css/app.css")
        self.assertIn(".dc-mobile-menu:not([open]) > .dc-mobile-nav { display: none;", css)
        self.assertIn("repeat(4,minmax(0,1fr))", css)
        self.assertIn("prefers-reduced-motion", css)
        self.assertIn("'partials/_nav_links.html'", source(SHARED / "partials/_site_header.html"))
        self.assertIn("<dialog", source(SHARED / "partials/_detail_dialog.html"))

    def test_every_form_is_protected_and_pages_carry_no_scripts(self):
        pages = [path for folder in ("templates", "dashboard/templates", "runners/templates", "repositories/templates")
                 for path in (BACKEND / folder).rglob("*.html")]
        self.assertGreater(len(pages), 25)
        for path in pages:
            with self.subTest(path=path.name):
                markup = source(path)
                self.assertEqual(markup.count('method="post"'), markup.count("{% csrf_token %}"))
                if "account/" not in str(path):  # The sign-in pages load Turnstile.
                    self.assertNotIn("<script>", markup)
                self.assertNotRegex(markup, r"\son[a-z]+=")

    def test_fixture_relationships_and_provider_labels(self):
        fixture = json.loads(source(STATIC / "data/workspace.json"))
        task_ids = {task["id"] for task in fixture["tasks"]}
        projects = {project["id"] for project in fixture["projects"]}
        stories = {story["id"]: story for story in fixture["stories"]}
        sprints = {sprint["id"]: sprint for sprint in fixture["sprints"]}
        self.assertEqual(len(stories), len(fixture["stories"]))
        self.assertEqual(len(sprints), len(fixture["sprints"]))
        for story in stories.values():
            self.assertIn(story["project"], projects)
            if story["sprint"]:
                self.assertEqual(story["project"], sprints[story["sprint"]]["project"])
        statuses = dict(fixture["statuses"])
        self.assertEqual(len(task_ids), len(fixture["tasks"]))
        for task in fixture["tasks"]:
            self.assertEqual(task["project"], stories[task["story"]]["project"])
            self.assertEqual(task["status_label"], statuses[task["status"]])
        for item in fixture["threads"] + fixture["events"]:
            self.assertIn(item["task"], task_ids)
            task = next(t for t in fixture["tasks"] if t["id"] == item["task"])
            self.assertEqual(item["project"], task["project"])
        self.assertEqual(
            {t["auth_provider"] for t in fixture["tasks"] if t["status"] == "auth_required"},
            {"codex", "claude"},
        )

    def test_navigation_only_inserts_pages_of_this_site(self):
        js = source(STATIC / "js/navigation.js")
        for token in ("url.origin !== location.origin", "credentials: 'same-origin'", "hasAttribute('data-dc-django')",
                      "script,iframe,object,embed", "location.assign(", "AbortController", "popstate", "history.pushState"):
            self.assertIn(token, js)
        self.assertNotIn("innerHTML", js)

    def test_pages_uses_same_shared_assets_and_fictional_fixture(self):
        html = source(BACKEND.parent / "docs/demo.html")
        self.assertIn("dashboard/css/app.css", html)
        self.assertIn("dashboard/js/workspace.js", html)
        self.assertIn("dashboard/js/demo.js", html)
        self.assertIn("Public demo", html)
        self.assertIn("fetch('backend/dashboard/static/dashboard/data/workspace.json?v=", source(STATIC / "js/demo.js"))


if __name__ == "__main__":
    unittest.main()

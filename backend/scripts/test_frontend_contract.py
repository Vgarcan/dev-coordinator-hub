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
        for name in ("home", "tasks", "agents", "conversations", "activity", "governance", "planning", "api"):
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
        self.assertIn("'partials/_nav_links.html'", source(SHARED / "partials/_topbar.html"))
        self.assertIn("<dialog", source(SHARED / "partials/_detail_dialog.html"))
        for name in ("_task_card", "_thread_card", "_agent_card"):
            self.assertIn('<details class="dc-record">', source(TEMPLATES / (name + ".html")))

    def test_no_demo_mutations_and_auth_help_remains_read_only(self):
        for name in ("tasks", "agents", "conversations", "activity", "governance", "_auth_required_help"):
            self.assertNotIn('method="post"', source(TEMPLATES / (name + ".html")))
        self.assertIn('method="get"', source(TEMPLATES / "tasks.html"))
        self.assertIn("task.status == 'auth_required'", source(TEMPLATES / "_task_detail.html"))
        self.assertIn("same non-root Linux account", source(TEMPLATES / "_auth_required_help.html"))
        self.assertIn("@staff_member_required", source(BACKEND / "repositories/views.py"))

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

    def test_ajax_uses_allowlisted_same_origin_get_and_full_redirect(self):
        js = source(STATIC / "js/navigation.js")
        for token in ("url.origin === location.origin", "allowed.has(url.pathname)",
                      "credentials:'same-origin'", "response.redirected",
                      "location.assign(response.url)", "AbortController", "popstate",
                      "history.pushState", 'form[data-dc-filter]'):
            self.assertIn(token, js)
        self.assertNotIn("method:'POST'", js)

    def test_pages_uses_same_shared_assets_and_fictional_fixture(self):
        html = source(BACKEND.parent / "docs/demo.html")
        self.assertIn("dashboard/css/app.css", html)
        self.assertIn("dashboard/js/workspace.js", html)
        self.assertIn("dashboard/js/demo.js", html)
        self.assertIn("Public demo", html)
        self.assertIn("fetch('backend/dashboard/static/dashboard/data/workspace.json?v=", source(STATIC / "js/demo.js"))


if __name__ == "__main__":
    unittest.main()

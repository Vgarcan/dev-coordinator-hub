from config.view_tests import demo_workspace, isolated_views
from django.test import SimpleTestCase
from django.urls import reverse

@isolated_views
class EmptyWorkspaceTests(SimpleTestCase):
    def test_initial_workspace(self):
        response = self.client.get('/', {'project': 'ui'})
        self.assertContains(response, 'No projects yet.')
        self.assertEqual(response.context['selected_project'], '')
        for key in ('projects', 'tasks', 'stories', 'sprints', 'agents', 'threads', 'events'):
            self.assertEqual(response.context[key], [])
        for path in ('/', '/projects/', '/stories/', '/sprints/', '/timeline/',
                     '/tasks/', '/tasks/?mode=board', '/agents/', '/activity/', '/conversations/'):
            with self.subTest(path=path):
                page = self.client.get(path)
                self.assertNotContains(page, 'DEMO-')
                self.assertNotContains(page, 'dc-demo-label')
                self.assertNotContains(page, 'data-start-guide')



@demo_workspace
@isolated_views
class DashboardHomeTests(SimpleTestCase):
    """Keep the initial user-facing route and its truthful status testable."""

    def test_home_page_renders_without_a_database(self):
        response = self.client.get(reverse('dashboard:home'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Project cockpit')
        self.assertContains(response, 'Not connected to agents')
        self.assertTemplateUsed(response, 'dashboard/home.html')
        self.assertTemplateUsed(response, 'base.html')
        self.assertTemplateUsed(response, 'dashboard/_task_card.html')
        self.assertTemplateUsed(response, 'partials/_module.html')
        self.assertTemplateUsed(response, 'partials/_site_header.html')
        self.assertTemplateUsed(response, 'partials/_nav_links.html')
        self.assertContains(response, 'class="dc-desktop-nav"')
        self.assertContains(response, 'class="dc-mobile-menu"')
        self.assertContains(response, 'dashboard/css/app.css')
        self.assertContains(response, 'Skip to main content')
        self.assertContains(response, 'aria-current="page"')
        self.assertContains(response, reverse('repositories:list'))
        self.assertContains(response, reverse('dashboard:tasks'))
        self.assertContains(response, reverse('dashboard:agents'))

    def test_admin_requires_authentication(self):
        """The standard Django admin must not expose its index anonymously."""
        response = self.client.get('/admin/')
        self.assertEqual(response.status_code, 302)
        self.assertIn('/admin/login/', response['Location'])

@demo_workspace
@isolated_views
class DashboardTaskDemoTests(SimpleTestCase):
    """Keep fictional task browsing separate from operational coordination."""

    def test_demo_page_uses_shared_templates(self):
        response = self.client.get(reverse('dashboard:tasks'))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'dashboard/tasks.html')
        self.assertTemplateUsed(response, 'dashboard/_post.html')
        self.assertTemplateUsed(response, 'base.html')
        self.assertContains(response, 'Simulation only')
        self.assertContains(response, 'No agents are connected')
        self.assertContains(response, 'DEMO-001')
        self.assertEqual(len(response.context['tasks']), 11)

    def test_status_filter_is_read_only(self):
        response = self.client.get(reverse('dashboard:tasks'), {'status': 'review'})
        self.assertEqual([item['id'] for item in response.context['tasks']], ['DEMO-003'])
        self.assertContains(response, 'DEMO-003')
        self.assertNotContains(response, 'DEMO-001')

    def test_unknown_status_does_not_change_results(self):
        response = self.client.get(reverse('dashboard:tasks'), {'status': 'untrusted'})
        self.assertFalse(response.context['is_filtered'])
        self.assertEqual(len(response.context['tasks']), 11)

    def test_no_mock_records_for_a_valid_status(self):
        response = self.client.get(reverse('dashboard:tasks'), {'status': 'running'})
        self.assertEqual(response.context['tasks'], [])
        self.assertContains(response, 'No tasks in this state')

    def test_mock_page_has_no_write_controls(self):
        response = self.client.get(reverse('dashboard:tasks'))
        self.assertNotContains(response, 'method="post"')
        self.assertNotContains(response, 'Run agent')
        self.assertNotContains(response, 'Approve task')

    def test_auth_required_is_a_read_only_provider_bound_pause(self):
        response = self.client.get(reverse('dashboard:tasks'), {
            'status': 'auth_required',
        })
        self.assertEqual(
            [(item['id'], item['auth_provider']) for item in response.context['tasks']],
            [('DEMO-005', 'codex'), ('DEMO-006', 'claude')],
        )
        self.assertTemplateUsed(response, 'dashboard/_auth_required_help.html')
        self.assertContains(response, 'Authentication required')
        self.assertContains(response, 'codex login')
        self.assertContains(response, 'claude auth login')
        self.assertContains(response, 'No credentials or device codes')
        self.assertNotContains(response, 'method="post"')
        self.assertNotContains(response, '<input type="password"')

    def test_normal_task_filters_never_show_auth_instructions(self):
        response = self.client.get(reverse('dashboard:tasks'), {'status': 'review'})
        self.assertNotContains(response, 'codex login')
        self.assertNotContains(response, 'claude auth login')

class DotenvConfigurationTests(SimpleTestCase):
    """Local .env is optional and never overwrites process configuration."""

    def test_existing_os_environment_value_takes_precedence(self):
        import os
        import tempfile
        from pathlib import Path
        from unittest.mock import patch

        from dotenv import load_dotenv

        with tempfile.TemporaryDirectory() as directory:
            sample = Path(directory) / '.env'
            sample.write_text('DCH_TEST_SETTING=from_file\n', encoding='utf-8')
            with patch.dict(os.environ, {'DCH_TEST_SETTING': 'from_process'}):
                load_dotenv(dotenv_path=sample, override=False)
                self.assertEqual(os.environ['DCH_TEST_SETTING'], 'from_process')

    def test_missing_dotenv_is_optional(self):
        import tempfile
        from pathlib import Path

        from dotenv import load_dotenv

        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / 'missing.env'
            self.assertFalse(load_dotenv(dotenv_path=missing, override=False))

@demo_workspace
@isolated_views
class DashboardAgentGalleryTests(SimpleTestCase):
    """A public-safe role preview is never mistaken for live agent inventory."""

    def test_gallery_renders_three_fictional_profiles(self):
        response = self.client.get(reverse('dashboard:agents'))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'dashboard/agents.html')
        self.assertTemplateUsed(response, 'dashboard/_agent_card.html')
        self.assertTemplateUsed(response, 'base.html')
        self.assertTemplateUsed(response, 'partials/_nav_links.html')
        self.assertEqual(
            [agent['key'] for agent in response.context['agents']],
            ['codex', 'claude', 'ollama'],
        )
        self.assertContains(response, 'Codex CLI')
        self.assertContains(response, 'Claude Code')
        self.assertContains(response, 'Ollama')
        self.assertContains(response, 'Concept only')
        self.assertContains(response, 'Not connected')

    def test_gallery_has_no_agent_controls_or_backend_probes(self):
        response = self.client.get(reverse('dashboard:agents'))
        self.assertNotContains(response, 'method="post"')
        self.assertNotContains(response, 'Run agent')
        self.assertNotContains(response, 'Connect agent')
        self.assertNotContains(response, 'Approve task')
        self.assertContains(response, 'No authentication, model availability,')

    def test_navigation_marks_only_agents_active(self):
        response = self.client.get(reverse('dashboard:agents'))
        rendered = response.content.decode('utf-8')
        # Template whitespace between attributes is intentional.
        self.assertRegex(rendered, r'href="/agents/"\s+aria-current="page"')
        self.assertNotRegex(rendered, r'href="/"\s+aria-current="page"')

    def test_overview_links_to_gallery(self):
        response = self.client.get(reverse('dashboard:home'))
        self.assertContains(response, reverse('dashboard:agents'))

@demo_workspace
@isolated_views
class WorkspaceContextTests(SimpleTestCase):
    """Scoped examples and relationships remain server-rendered without JS."""

    def test_project_scope_filters_overview(self):
        response = self.client.get(reverse('dashboard:home'), {'project': 'ui'})
        self.assertEqual([item['id'] for item in response.context['tasks']], ['DEMO-003', 'DEMO-007', 'DEMO-008', 'DEMO-010', 'DEMO-011'])
        self.assertEqual(len(response.context['threads']), 1)
        self.assertContains(response, 'Navigation review requested')

    def test_attention_filter_and_search(self):
        response = self.client.get(reverse('dashboard:tasks'), {'status': 'attention', 'q': 'Codex'})
        self.assertEqual([item['id'] for item in response.context['tasks']], ['DEMO-005'])

    def test_conversation_links_to_work_item(self):
        response = self.client.get(reverse('dashboard:conversations'), {'task': 'DEMO-003', 'project': 'ui'})
        self.assertContains(response, 'Review test evidence')
        self.assertNotContains(response, 'Missing authorisation')
        self.assertContains(response, '/tasks/?q=DEMO-003')
        self.assertContains(response, 'Read-only preview')
        self.assertNotContains(response, 'method="post"')

    def test_activity_never_claims_live_telemetry(self):
        response = self.client.get(reverse('dashboard:activity'))
        self.assertContains(response, 'not a live audit trail')
        self.assertEqual(response.status_code, 200)

    def test_governance_reports_unverified_quota(self):
        response = self.client.get(reverse('dashboard:governance'))
        self.assertContains(response, 'Actual quota is unknown')

    def test_ajax_get_renders_same_server_template(self):
        response = self.client.get(reverse('dashboard:tasks'), HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertTemplateUsed(response, 'base.html')
        self.assertContains(response, 'id="main-content"')

    def test_project_to_story_to_sprint_and_work(self):
        project = {'project': 'ui'}
        response = self.client.get(reverse('dashboard:home'), project)
        self.assertContains(response, 'class="dc-tile"', count=9)
        self.assertContains(response, '/stories/?project=ui')
        response = self.client.get(reverse('dashboard:stories'), {**project, 'story': 'US-124'})
        self.assertEqual(len(response.context['stories']), 1)
        self.assertContains(response, 'Acceptance criteria')
        self.assertContains(response, 'sprint=SP-12')
        response = self.client.get(reverse('dashboard:sprints'), {**project, 'sprint': 'SP-12'})
        self.assertEqual(response.context['sprints'][0]['completed'], 1)
        self.assertContains(response, '1/2 stories complete')
        response = self.client.get(reverse('dashboard:tasks'), {
            **project, 'story': 'US-124', 'mode': 'board',
        })
        self.assertEqual([t['id'] for t in response.context['tasks']], ['DEMO-003', 'DEMO-011'])
        self.assertContains(response, 'class="dc-board-column"', count=4)

    def test_backlog_and_cross_project_sprint(self):
        response = self.client.get(reverse('dashboard:stories'), {'project': 'ui', 'sprint': 'backlog'})
        self.assertEqual([s['id'] for s in response.context['stories']], ['US-127'])
        response = self.client.get(reverse('dashboard:stories'), {'project': 'ui', 'sprint': 'SP-07'})
        self.assertContains(response, 'No stories match this scope.')

    def test_work_feed_shows_public_discussions_in_recent_order(self):
        response = self.client.get(reverse('dashboard:tasks'))
        self.assertTemplateUsed(response, 'dashboard/_post.html')
        self.assertTemplateUsed(response, 'dashboard/_messages.html')
        self.assertContains(response, 'class="dc-discussion"', count=3)
        self.assertContains(response, 'data-practice', count=3)
        self.assertEqual([t['id'] for t in response.context['tasks'][:3]],
                         ['DEMO-004', 'DEMO-003', 'DEMO-001'])
        filtered = self.client.get(reverse('dashboard:tasks'), {'project': 'ui', 'status': 'attention'})
        self.assertContains(filtered, 'class="dc-post dc-panel"', count=1)
        self.assertContains(filtered, '3 messages')
        self.assertNotContains(filtered, 'no immutable approval')

    def test_switch_project_with_story_and_an_empty_thread(self):
        from unittest.mock import patch
        from .catalogue import DATA

        empty = {**DATA['threads'][2], 'messages': []}
        with patch.dict(DATA, {'threads': [empty]}):
            response = self.client.get(reverse('dashboard:tasks'), {
                'project': 'docs', 'story': 'US-124',
            })
        self.assertEqual(response.context['selected_story'], '')
        self.assertContains(response, 'class="dc-post dc-panel"', count=2)
        self.assertNotContains(response, 'class="dc-discussion"')

"""The workspace shows real jobs, and says so honestly when there is nothing to show."""
from datetime import timedelta
import re
from uuid import uuid4

from config.view_tests import isolated_views
from django.test import Client, SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from runners.glossary import TERMS
from runners.models import Account, Agent, Change, Entry, Goal, History, Job, JobEvent, Project, Reading, Relay, Runner
from runners.urls import urlpatterns
from runners.tests import CARD, Base as RunnerBase
from runners.templatetags.office import plain, rich

SCREENS = ('/', '/tasks/', '/tasks/?mode=board', '/conversations/', '/activity/', '/runners/goals/', '/runners/questions/',
           '/runners/decisions/', '/runners/timeline/', '/runners/spending/',
           '/governance/', '/repositories/', '/runners/', '/runners/agents/', '/runners/agents/new/', '/runners/settings/',
           *(f'/runners/settings/?tab={tab}' for tab in ('projects', 'accounts', 'alerts', 'copies', 'changes')),
           '/runners/questions/?tab=answered', '/runners/spending/?tab=models', '/runners/spending/?tab=subscriptions')


@isolated_views
class WorkspaceTests(RunnerBase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.staff)

    def other(self, key='code/dos'):
        return Project.objects.create(runner=self.runner, key=key, commit='b' * 40, enabled=True)

    def test_every_screen_needs_staff(self):
        for path in SCREENS:
            with self.subTest(path=path):
                self.assertEqual(Client().get(path).status_code, 302)
                self.assertEqual(self.client.get(path, follow=True).status_code, 200)  # The timeline goes to the only project.

    def test_every_button_needs_staff(self):
        for route in urlpatterns:
            kwargs = {'pk': 1} if '<int:pk>' in str(route.pattern) else {'key': uuid4()} if '<uuid:key>' in str(route.pattern) else {}
            if '<slug:commit>' in str(route.pattern):
                kwargs['commit'] = 'a' * 40
            address = reverse('runners:' + route.name, kwargs=kwargs)
            with self.subTest(route=route.name):
                for answer in (Client().get(address), Client().post(address)):
                    # A button may refuse the method first. Nothing gets further than that.
                    self.assertIn(answer.status_code, (302, 405))
                    self.assertTrue(answer.status_code == 405 or '/login/' in answer.url)

    def test_screens_share_the_shell_and_every_button_points_to_something(self):
        job = self.job(state='done', result=CARD, agent='Ana')
        self.job(kind='ask', state='done', result={'answer': 'x'}, cost=5, started=timezone.now(), finished=timezone.now())
        used, managed = set(), self.other()
        for post in ('manager', 'head'):
            Agent.objects.create(project=managed, name=post, post=post, purpose=post, account=self.account)
        step = {'agent': 'head', 'account': 'personal', 'model': '', 'effort': '', 'instructions': '', 'part': 'lead'}
        # Two plans and a question at once: every button keeps its own identity.
        for hold in ('plan', 'plan', 'question'):
            relay = Relay.objects.create(project=managed, prompt=hold, requested_by='x', managed=True, max_tokens=50_000, hold=hold,
                                         steps=[step, {**step, 'part': 'worker', 'task': 'Look'}, step])
            self.job(project=managed, relay=relay, step=1, kind='lead', state='done', agent='head',
                     result={'action': 'ask', 'answer': '', 'hires': []})
        Entry.objects.create(project=managed, relay=relay, kind='question', author='head', text='Which?')
        History.objects.create(project=managed, mark='m', seen=timezone.now(), data={
            'branch': 'x', 'base': 'main', 'base_commit': '', 'remote': '', 'changed': 0, 'more': False, 'branches': [], 'commits': []})
        Runner.objects.update(places={'folder': 'mine', 'existing': ['site']}, version='0.20.0')
        type(managed).objects.filter(pk=managed.pk).update(changeable=True, commit='a' * 40)
        Project.objects.filter(pk=managed.pk).update(held={'SHOP_KEY': []}, check_command='make pay')
        Runner.objects.update(seal='TUlJQ')
        Reading.objects.create(project=managed, state='done', known='a' * 40, data={'files': [['a.txt', 1, '']], 'left': 0}, moved=timezone.now())
        for path in (*SCREENS, '/runners/projects/new/', f'/runners/projects/{self.project.pk}/', f'/runners/projects/{managed.pk}/', f'/runners/projects/{managed.pk}/?tab=team', f'/runners/projects/{managed.pk}/files/', f'/runners/projects/{managed.pk}/keys/', f'/runners/projects/{managed.pk}/?tab=knowledge', f'/runners/projects/{managed.pk}/history/', f'/runners/relays/{relay.pk}/',
                     f'/runners/jobs/{job.pk}/', f'/runners/agents/{self.agent.pk}/'):
            html = self.client.get(path).content.decode()
            ids = re.findall(r'\sid="([^"]+)"', html)
            with self.subTest(path=path):
                self.assertIn('<html lang="en">', html)
                self.assertIn('Dev Office</title>', html)
                self.assertEqual(html.count('<h1'), 1)
                # The browser refuses anything written inside the page. See config.access.ContentPolicy.
                self.assertFalse(re.findall(r'<script(?![^>]*\ssrc=)[^>]*>|\son[a-z]+="', html))
                self.assertEqual(len(ids), len(set(ids)), [name for name in ids if ids.count(name) > 1])
                self.assertFalse(set(re.findall(r'(?:popovertarget|data-copy|aria-labelledby|for)="([^"]+)"', html)) - set(ids))
                self.assertEqual(len(re.findall(r'<(?:div|section|p|nav)[^>]*\sdata-live', html)),
                                 len(re.findall(r'<(?:div|section|p|nav)[^>]*\sid="[^"]+"[^>]*\sdata-live', html)))
            used |= set(re.findall(r'class="why" popovertarget="help-([a-z]+)"', html))
        # The rest appear while the settings are unlocked or a server is connected.
        self.assertLessEqual(used, set(TERMS))
        self.assertGreaterEqual(len(used), len(TERMS) - 5, set(TERMS) - used)

    def test_new_installation(self):
        for model in (Agent, Account, Project, Runner):
            model.objects.all().delete()
        self.assertContains(self.client.get('/'), 'Connect the server that holds your code.')
        for path in SCREENS:
            with self.subTest(path=path):
                page = self.client.get(path)
                self.assertEqual(page.status_code, 200)
                self.assertNotContains(page, 'DEMO-')

    def test_the_first_steps_are_offered_one_at_a_time(self):
        self.assertNotContains(self.client.get('/'), 'Create your first agent.')
        Agent.objects.all().delete()
        self.assertContains(self.client.get('/'), 'Create your first agent.')
        Project.objects.all().delete()
        self.assertContains(self.client.get('/'), 'Enable the first project')
        Account.objects.all().delete()
        self.assertContains(self.client.get('/'), 'Connect your Claude or ChatGPT account.')

    def test_the_dashboard_counts_work_and_says_what_needs_the_owner(self):
        Runner.objects.update(last_seen=timezone.now() - timedelta(hours=1))
        self.job(state='running', agent='Ana', kind='ask', prompt='Look at this')
        self.job(project=self.other(), state='done', result=CARD)
        self.job(project=self.other('code/tres'), state='failed', error='limit')
        page = self.client.get('/')
        self.assertNotContains(page, 'Connect the chat account')  # Nobody uses it yet.
        Agent.objects.create(name='Beto', account=self.chat)
        page = self.client.get('/')
        for text in ('1 in progress', '1 to review', '3 enabled', 'casa is not responding', 'Summary of dos ready',
                     'Connect the chat account', 'The request on tres failed', 'Ana: working'):
            self.assertContains(page, text)
        self.assertContains(page, 'class="dc-tile"', count=10)

    def test_a_later_success_clears_the_warning(self):
        self.job(state='failed', error='limit')
        self.assertContains(self.client.get('/'), 'The request on app failed')
        self.job(state='done', kind='ask', prompt='x', result={'answer': 'y'})
        self.assertNotContains(self.client.get('/'), 'The request on app failed')

    def test_project_scope(self):
        """The project chosen anywhere filters every screen until another is chosen. An address can ask for its own."""
        other, choose = self.other(), reverse('dashboard:choose')
        self.job(kind='ask', prompt='Question de app', state='done', result={'answer': 'x'})
        self.job(project=other, kind='ask', prompt='Question de dos', state='done', result={'answer': 'x'})
        Change.objects.create(user='owner', text='A setting')
        lists = ('/', '/tasks/', '/tasks/?mode=board', '/conversations/', '/activity/')
        for path in lists:
            with self.subTest(path=path):
                self.assertContains(page := self.client.get(path), 'Question de app')
                self.assertContains(page, 'Question de dos')
        self.assertContains(page := self.client.get('/tasks/', {'project': other.pk}), 'Question de dos')
        self.assertNotContains(page, 'Question de app')
        self.assertEqual(self.client.post(choose, {'project': self.project.pk, 'next': '/tasks/?'}).url, '/tasks/')
        for path in lists:
            with self.subTest(path=path, chosen=True):
                self.assertContains(page := self.client.get(path), 'Question de app')
                self.assertNotContains(page, 'Question de dos')
                self.assertContains(page, f'<option value="{self.project.pk}" selected>')
        for value in ('', 'x', '-1', '٣', '99999999999999999999', '777'):
            self.assertContains(self.client.get('/tasks/', {'project': value}), 'Question de dos')
        for value in ('', 'x', '777'):
            self.client.post(choose, {'project': self.project.pk})
            self.client.post(choose, {'project': value})
            self.assertContains(self.client.get('/tasks/'), 'Question de dos')
        # A project that is no longer in use stops filtering.
        self.client.post(choose, {'project': other.pk})
        Project.objects.filter(pk=other.pk).update(enabled=False)
        self.assertContains(self.client.get('/tasks/'), 'Question de app')
        self.assertEqual(self.client.get(choose).status_code, 405)
        self.assertEqual(Client().post(choose, {'project': self.project.pk}).status_code, 302)

    def test_every_button_enters_with_the_chosen_project(self):
        other = self.other()
        Agent.objects.create(name='Mine', project=self.project, account=self.account)
        Agent.objects.create(name='Theirs', project=other, account=self.account)
        for project in (self.project, other):
            Goal.objects.create(project=project, title=f'Goal of {project.title}')
            Entry.objects.create(project=project, kind='question', author='Ana', text=f'Question of {project.title}')
            Entry.objects.create(project=project, kind='decision', author='Ana', text=f'Decision of {project.title}')
        self.client.post(reverse('dashboard:choose'), {'project': other.pk})
        home = self.client.get('/')
        self.assertContains(home, '<h1>dos</h1>')
        self.assertContains(home, '2 in your team')  # Its own and the one that helps everywhere.
        self.assertContains(home, f'href="/runners/projects/{other.pk}/"')
        for name, mine, theirs in (('agents', 'Mine', 'Theirs'), ('goals', 'Goal of app', 'Goal of dos'), ('questions', 'Question of app', 'Question of dos'),
                                   ('decisions', 'Decision of app', 'Decision of dos')):
            with self.subTest(name=name):
                self.assertContains(page := self.client.get(reverse('runners:' + name)), theirs)
                self.assertNotContains(page, mine)
        self.assertEqual(self.client.get(reverse('runners:timeline')).url, f'/runners/projects/{other.pk}/history/')
        self.assertEqual(self.client.get(reverse('runners:spending')).context['selected_project'], other)
        self.assertContains(self.client.get(reverse('runners:agent-new')), f'<option value="{other.pk}" selected>')

    def test_filters_search_and_board(self):
        self.job(state='queued', kind='ask', prompt='Waiting', agent='Ana')
        other = self.other()
        self.job(project=other, state='done', kind='ask', prompt='Question <b>finished</b>', result={'answer': '**Yes**'}, agent='Beto')
        self.job(project=other, state='done', result=CARD)
        self.job(project=other, state='failed', error='timeout', kind='ask', prompt='The one that failed')
        expected = {'': 4, 'open': 1, 'review': 1, 'done': 1, 'failed': 1, 'made-up': 4}
        for status, count in expected.items():
            with self.subTest(status=status):
                self.assertContains(self.client.get('/tasks/', {'status': status}), '<article class="dc-post', count=count)
        page = self.client.get('/tasks/', {'q': 'finished'})
        self.assertContains(page, 'Question &lt;b&gt;finished&lt;/b&gt;')
        self.assertContains(page, '<strong>Yes</strong>')
        self.assertEqual([job.prompt for job in page.context['page']], ['Question <b>finished</b>'])
        self.assertContains(self.client.get('/tasks/', {'agent': 'Beto'}), '<article class="dc-post', count=1)
        board = self.client.get('/tasks/', {'mode': 'board'})
        self.assertContains(board, 'class="dc-board-column"', count=4)
        self.assertEqual([total for _, _, total, _ in board.context['columns']], [1, 0, 1, 2])

    def test_pages_keep_the_filters(self):
        for number in range(17):
            self.job(state='done', kind='ask', prompt=f'Question {number}', result={'answer': 'x'})
        self.assertContains(self.client.get('/tasks/', {'q': 'Question'}), 'q=Question&amp;page=2')
        self.assertContains(self.client.get('/tasks/', {'q': 'Question', 'page': '2'}), '<article class="dc-post', count=2)
        self.assertEqual(self.client.get('/tasks/', {'page': 'x'}).status_code, 200)

    def test_actions_return_to_the_screen_where_they_were(self):
        job = self.job()
        cancel = reverse('runners:cancel', args=[job.pk])
        self.assertEqual(self.client.post(cancel, {'next': '/tasks/?status=open'}).url, '/tasks/?status=open')
        for bad in ('//evil.example/', 'https://evil.example/', 'javascript:alert(1)', '/\\evil.example', ''):
            with self.subTest(bad=bad):
                self.assertEqual(self.client.post(cancel, {'next': bad}).url, reverse('runners:job', args=[job.pk]))

    def test_repeating_only_fills_the_form(self):
        old = self.job(kind='ask', prompt='And <this>?', agent='Ana', state='done', result={'answer': 'x'})
        page = self.client.get(reverse('runners:project', args=[self.project.pk]), {'repeat': str(old.pk)})
        self.assertContains(page, 'And &lt;this&gt;?</textarea>')
        other = self.client.get(reverse('runners:project', args=[self.other().pk]), {'repeat': str(old.pk)})
        self.assertNotContains(other, 'And &lt;this')
        self.assertEqual(self.client.get(reverse('runners:project', args=[self.project.pk]), {'repeat': 'x'}).status_code, 200)
        self.assertEqual(Job.objects.count(), 1)

    def test_running_work_shows_its_last_step(self):
        job = self.job(state='running', kind='ask', prompt='x')
        for number, text in enumerate(('Copy ready', 'Reads README.md')):
            JobEvent.objects.create(job=job, seq=number, text=text)
        page = self.client.get('/tasks/')
        self.assertContains(page, 'Reads README.md')
        self.assertContains(page, 'data-confirm=')

    def test_old_addresses(self):
        self.assertRedirects(self.client.get('/projects/'), '/runners/')
        self.assertRedirects(self.client.get('/agents/'), '/runners/agents/')


class FormattingTests(SimpleTestCase):
    def test_answers_are_escaped_before_they_are_formatted(self):
        html = rich('# Uno\n**dos** `<b>`\n- a\n- [x](javascript:alert(1))\n1. b\n```\n<script>x</script>\n**no**\n```\n<img src=x onerror=1>')
        self.assertEqual(re.sub(r'>\n<', '><', html).strip(), '<h3>Uno</h3><p><strong>dos</strong> <code>&lt;b&gt;</code></p><ul><li>a</li>'
                         '<li>[x](javascript:alert(1))</li></ul><ol><li>b</li></ol><pre><code>&lt;script&gt;x&lt;/script&gt;\n**no**\n</code></pre>'
                         '<p>&lt;img src=x onerror=1&gt;</p>')
        self.assertEqual(rich('```\nsin cerrar'), '<pre><code>sin cerrar</code></pre>\n')
        self.assertEqual(plain('## Uno\n- **dos** `tres`'), 'Uno dos tres')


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

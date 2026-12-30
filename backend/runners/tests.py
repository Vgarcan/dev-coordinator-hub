import json
from pathlib import Path
import sys
from unittest import skipUnless
from uuid import uuid4

from config.view_tests import isolated_views
from django.contrib.auth.models import User
from django.core.cache import cache, caches
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.test import Client, LiveServerTestCase, SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from . import api_urls
from .api import digest
from .cards import clean_card
from .models import Job, JobEvent, Project, Runner

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'runner'))

TOKEN = 't' * 43
CARD = {'summary': 'Una web', 'stack': ['Django'], 'commands': [], 'layout': [],
        'risks': ['<script>alert(1)</script>'], 'questions': [], 'next_steps': []}


class Base(TestCase):
    def setUp(self):
        self.runner = Runner.objects.create(
            name='casa', token_sha256=digest(TOKEN),
            accounts=[{'name': 'personal', 'provider': 'claude', 'ready': True},
                      {'name': 'otra', 'provider': 'claude', 'ready': False}])
        self.project = Project.objects.create(runner=self.runner, key='code/app', commit='a' * 40)
        self.staff = User.objects.create_superuser('owner', password='x')

    def job(self, **values):
        return Job.objects.create(**{'project': self.project, 'account': 'personal', 'requested_by': 'owner', **values})

    def call(self, name, body=None, token=TOKEN, **kwargs):
        return self.client.post(reverse('runner_api:' + name, kwargs=kwargs), json.dumps(body or {}),
                                content_type='application/json', secure=True,
                                headers={'Authorization': 'Bearer ' + token})


class ProtocolTests(Base):
    """These run with the real administrator gate in place."""

    def test_every_route_requires_a_runner_token(self):
        for route in api_urls.urlpatterns:
            kwargs = {'key': uuid4()} if 'uuid' in str(route.pattern) else {}
            with self.subTest(route=route.name):
                self.assertTrue(route.callback.runner_only)
                for token in ('', 'x' * 43, digest(TOKEN)):
                    self.assertEqual(self.call(route.name, token=token, **kwargs).status_code, 401)
        self.client.force_login(self.staff)
        self.assertEqual(self.client.post('/runner/v1/hello/', secure=True).status_code, 401)

    def test_token_opens_nothing_else(self):
        for path in ('/', '/runners/', '/admin/', '/api/v1/projects/ui/'):
            page = self.client.get(path, secure=True, headers={'Authorization': 'Bearer ' + TOKEN})
            self.assertEqual(page.url, '/accounts/login/')

    def test_plain_http_is_redirected_without_answering(self):
        self.assertEqual(self.client.post('/runner/v1/hello/', headers={'Authorization': 'Bearer ' + TOKEN}).status_code, 301)

    def test_revoked_token(self):
        self.assertEqual(self.call('hello').json(), {'runner': 'casa'})
        Runner.objects.update(token_sha256=None)
        self.assertEqual(self.call('hello').status_code, 401)

    def test_sync_replaces_inventory(self):
        body = {'version': '1', 'accounts': [{'name': 'a', 'provider': 'claude', 'ready': 'yes'}],
                'projects': [{'key': 'code/new', 'branch': '', 'commit': '', 'dirty': True}]}
        self.assertEqual(self.call('sync', body).status_code, 200)
        self.project.refresh_from_db()
        self.runner.refresh_from_db()
        self.assertFalse(self.project.available)
        self.assertEqual(self.runner.ready_accounts, [])
        self.assertTrue(self.runner.online)
        self.assertTrue(self.runner.projects.get(key='code/new').dirty)
        for bad in ({'key': ''}, {'key': 'a\nb'}, {'key': 'x' * 201}, 'text'):
            with self.subTest(bad=bad):
                self.assertEqual(self.call('sync', {**body, 'projects': [bad]}).status_code, 400)

    def test_one_job_at_a_time_and_no_silent_retry(self):
        job = self.job()
        self.assertEqual(self.call('claim').json()['job'],
                         {'id': str(job.pk), 'project': 'code/app', 'account': 'personal'})
        self.assertIsNone(self.call('claim').json()['job'])
        job.refresh_from_db()
        self.assertEqual((job.state, job.error), ('failed', 'interrupted'))

    def test_idle_polling_does_not_write(self):
        self.call('claim')
        with CaptureQueriesContext(connection) as queries:
            for _ in range(3):
                self.call('claim')
        self.assertFalse([q['sql'] for q in queries if not q['sql'].startswith('SELECT')])

    def test_another_runner_cannot_touch_the_job(self):
        job = self.job(state='running')
        Runner.objects.create(name='otro', token_sha256=digest('z' * 43))
        self.assertIsNone(self.call('claim', token='z' * 43).json()['job'])
        for name in ('events', 'finish'):
            self.assertEqual(self.call(name, {'events': [], 'state': 'cancelled'}, 'z' * 43, key=job.pk).status_code, 400)
        job.refresh_from_db()
        self.assertEqual(job.state, 'running')

    def test_progress_repeats_and_cancellation(self):
        job = self.job(state='running')
        body = {'events': [{'seq': 0, 'text': 'Lee README.md'}]}
        self.assertEqual(self.call('events', body, key=job.pk).json(), {'cancel': False})
        Job.objects.update(cancel_requested=True)
        self.assertEqual(self.call('events', body, key=job.pk).json(), {'cancel': True})
        self.assertEqual(JobEvent.objects.count(), 1)
        self.assertEqual(self.call('events', {'events': [{'seq': True, 'text': 'x'}]}, key=job.pk).status_code, 400)

    def test_finish(self):
        job = self.job(state='running')
        done = {'state': 'done', 'result': {**CARD, 'summary': 'Una\x00 web\ud800'}, 'commit': 'b' * 40}
        for bad in ({'state': 'queued'}, {'state': 'failed'}, {**done, 'error': 'login'},
                    {**done, 'result': {'summary': 'x'}}, {'state': 'failed', 'error': 'made up'}):
            self.assertEqual(self.call('finish', bad, key=job.pk).status_code, 400)
        for _ in range(2):
            self.assertEqual(self.call('finish', done, key=job.pk).status_code, 200)
        self.assertEqual(self.call('finish', {'state': 'cancelled'}, key=job.pk).status_code, 409)
        job.refresh_from_db()
        self.project.refresh_from_db()
        self.assertEqual(job.result, CARD)
        self.assertIsNone(self.project.card)


class CardTests(SimpleTestCase):
    def test_bounds(self):
        card = clean_card({**CARD, 'extra': 1, 'stack': ['x' * 5000] * 90})
        self.assertNotIn('extra', card)
        self.assertEqual((len(card['stack']), len(card['stack'][0])), (25, 1200))
        for bad in (None, [], {}, {**CARD, 'stack': 'x'}, {**CARD, 'layout': [{'path': 'a'}]}, {**CARD, 'risks': [1]}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                clean_card(bad)


@isolated_views
class ScreenTests(Base):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.staff)
        self.page = reverse('runners:project', args=[self.project.pk])
        self.request = reverse('runners:card', args=[self.project.pk])

    def test_staff_only_and_csrf(self):
        self.assertEqual(Client().get('/runners/').status_code, 302)
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.staff)
        self.assertEqual(strict.post(self.request, {'account': 'personal'}).status_code, 403)
        self.assertEqual(self.client.get(self.request).status_code, 405)

    def test_token_is_shown_once_and_replaces_the_previous(self):
        page = self.client.post('/runners/add/', {'name': 'nuevo'})
        token = page.context['issued']['token']
        self.assertContains(page, token)
        self.assertNotContains(self.client.get('/runners/'), token)
        runner = Runner.objects.get(name='nuevo')
        self.assertEqual(runner.token_sha256, digest(token))
        self.client.post(f'/runners/{runner.pk}/token/')
        self.assertFalse(Runner.objects.filter(token_sha256=digest(token)).exists())
        self.client.post(f'/runners/{runner.pk}/revoke/')
        runner.refresh_from_db()
        self.assertIsNone(runner.token_sha256)
        for name in ('casa', 'mal nombre', ''):
            self.client.post('/runners/add/', {'name': name})
        self.assertEqual(Runner.objects.count(), 2)

    def test_request_uses_a_ready_account_once(self):
        for account in ('otra', 'inventada'):
            self.client.post(self.request, {'account': account})
        self.assertFalse(Job.objects.exists())
        for _ in range(2):
            self.client.post(self.request, {'account': 'personal'})
        job = Job.objects.get()
        self.assertEqual(job.requested_by, 'owner')
        self.assertContains(self.client.get(self.page), 'Ver el trabajo en curso')

    def test_owner_decides_on_the_card(self):
        job = self.job(state='done', result=CARD, commit='b' * 40)
        page = self.client.get(reverse('runners:job', args=[job.pk]))
        self.assertContains(page, '&lt;script&gt;alert(1)')
        self.assertNotContains(page, '<script>alert(1)')
        review = reverse('runners:review', args=[job.pk])
        self.client.post(review, {'decision': 'accept'})
        self.client.post(review, {'decision': 'discard'})
        self.project.refresh_from_db()
        job.refresh_from_db()
        self.assertTrue(job.accepted)
        self.assertEqual((self.project.card, self.project.card_commit), (CARD, 'b' * 40))
        self.assertContains(self.client.get(self.page), 'De un commit anterior')

    def test_cancel(self):
        queued = self.job()
        self.client.post(reverse('runners:cancel', args=[queued.pk]))
        running = self.job(state='running')
        self.client.post(reverse('runners:cancel', args=[running.pk]))
        queued.refresh_from_db()
        running.refresh_from_db()
        self.assertEqual((queued.state, running.state, running.cancel_requested), ('cancelled', 'running', True))
        self.assertContains(self.client.get(reverse('runners:job', args=[running.pk])), 'Parando…')


class SharedCacheTests(TestCase):
    def test_login_limits_live_in_the_database(self):
        cache.set('attempts', 3)
        with connection.cursor() as cursor:
            cursor.execute('SELECT COUNT(*) FROM dch_cache')
            self.assertEqual(cursor.fetchone()[0], 1)
        self.assertTrue(cache.add('code', 1))
        self.assertFalse(caches.create_connection('default').add('code', 1))


try:
    from dch_runner import projects, worker
    from tests.support import Installation, jail_works
    JAIL = jail_works()
except (ImportError, OSError):
    JAIL = False


@skipUnless(JAIL, 'bubblewrap is not usable here')
@isolated_views
class EndToEndTests(LiveServerTestCase):
    """Office over HTTP, the real runner, the real jail and a stand-in for the AI program."""

    def setUp(self):
        self.runner = Runner.objects.create(name='casa', token_sha256=digest(TOKEN))
        self.install = Installation(url=self.live_server_url)
        self.addCleanup(self.install.close)
        self.client.force_login(User.objects.create_superuser('owner', password='x'))

    def round(self):
        worker.run(self.install.load(), once=True)

    def request_card(self):
        project = Project.objects.get()
        self.client.post(reverse('runners:card', args=[project.pk]), {'account': 'personal'})
        return Job.objects.first()

    def test_card_from_request_to_acceptance(self):
        self.round()
        job = self.request_card()
        self.round()
        job.refresh_from_db()
        self.assertEqual((job.state, job.error), ('done', ''))
        self.assertEqual(job.result['summary'], 'visible:; lista:si; Proyecto de prueba')
        self.assertEqual([event.text.split(' ')[0] for event in job.events.all()], ['Copia', 'Lee'])
        self.client.post(reverse('runners:review', args=[job.pk]), {'decision': 'accept'})
        self.assertContains(self.client.get(reverse('runners:project', args=[job.project_id])), 'make test')
        self.assertFalse(list((self.install.root / 'state/jobs').glob('*')))

    def test_signed_out_account_is_explained(self):
        self.round()
        job = self.request_card()
        (self.install.account / 'session').write_text('login')
        self.round()
        job.refresh_from_db()
        self.assertEqual((job.state, job.error), ('failed', 'login'))
        self.assertContains(self.client.get(reverse('runners:job', args=[job.pk])), 'dch-runner login personal')

    def test_folder_removed_after_the_request(self):
        self.round()
        job = self.request_card()
        self.install.edit(f'path = "{self.install.code}"', f'path = "{self.install.root}/state-x"')
        self.round()
        job.refresh_from_db()
        self.assertEqual((job.state, job.error), ('failed', 'not_allowed'))
        self.assertFalse(Project.objects.get().available)

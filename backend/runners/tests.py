from base64 import b64decode, b64encode
from datetime import timedelta
from html.parser import HTMLParser
from importlib import import_module
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from unittest import skipUnless
from unittest.mock import patch
from urllib.error import HTTPError
from uuid import uuid4

from allauth.mfa.models import Authenticator
from allauth.mfa.totp.internal.auth import TOTP, format_hotp_value, generate_totp_secret, hotp_value
from config.view_tests import isolated_views, make_job
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, padding
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.serialization import load_der_public_key
from django.apps import apps
from django.contrib.auth.models import AnonymousUser, User
from django.core.cache import cache, caches
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import CommandError, call_command
from django.db import IntegrityError, connection, transaction
from django.test.utils import CaptureQueriesContext
from django.test import Client, LiveServerTestCase, RequestFactory, SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape
from PIL import Image

from . import api_urls
from .api import PAIRING, PAIRING_MAX, digest
from .cards import clean_answer, clean_card, clean_note
from . import alerts, budgets, copies, faces, files, git_history, goals, keys, office, prices, spending, works
from .models import Account, Agent, Change, Device, Entry, Goal, History, Job, JobEvent, Photo, Picture, Project, Reading, Relay, Runner, Send, Start, Trial, Undo, Variable, Work
from .needs import Needs
from .templatetags.office import plain, rich

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'runner'))

TOKEN = 't' * 43
CARD = {'summary': 'Una web', 'stack': ['Django'], 'commands': [], 'layout': [],
        'risks': ['<script>alert(1)</script>'], 'questions': [], 'next_steps': []}


class Base(TestCase):
    def setUp(self):
        self.runner = Runner.objects.create(
            name='casa', token_sha256=digest(TOKEN), version='0.2.0',
            providers=[{'name': 'claude', 'version': '2', 'models': ['opus'], 'sign_in': False},
                       {'name': 'codex', 'version': '1', 'models': ['gpt-test'], 'sign_in': True}])
        self.account = Account.objects.create(runner=self.runner, name='personal', provider='claude', ready=True,
                                              in_file=True, model='opus')
        self.chat = Account.objects.create(runner=self.runner, name='chat', provider='codex')
        self.agent = Agent.objects.create(name='Ana', account=self.account, instructions='Eres Ana', effort='high')
        self.project = Project.objects.create(runner=self.runner, key='code/app', commit='a' * 40, enabled=True)
        self.staff = User.objects.create_superuser('owner', password='x')

    def job(self, **values):
        return make_job(**{'project': self.project, 'account': 'personal', 'requested_by': 'owner', **values})

    def call(self, name, body=None, token=TOKEN, **kwargs):
        return self.client.post(reverse('runner_api:' + name, kwargs=kwargs), json.dumps(body or {}),
                                content_type='application/json', secure=True,
                                headers={'Authorization': 'Bearer ' + token})


class ProtocolTests(Base):
    """These run with the real administrator gate in place."""

    def test_every_route_requires_a_runner_token(self):
        for route in api_urls.urlpatterns:
            if route.name == 'pair':
                continue  # Closed unless the owner opens it. See PairingTests.
            kwargs = {name: uuid4() if name == 'key' else 1 for name in route.pattern.converters}
            with self.subTest(route=route.name):
                self.assertTrue(route.callback.runner_only)
                for token in ('', 'x' * 43, digest(TOKEN)):
                    self.assertEqual(self.call(route.name, token=token, **kwargs).status_code, 401)
        self.client.force_login(self.staff)
        self.assertEqual(self.client.post('/runner/v1/hello/', secure=True).status_code, 401)

    def test_token_opens_nothing_else(self):
        for path in ('/', '/runners/', '/runners/settings/', '/runners/agents/', '/admin/', '/runners/goals/'):
            page = self.client.get(path, secure=True, headers={'Authorization': 'Bearer ' + TOKEN})
            self.assertEqual(page.url.partition('?')[0], '/accounts/login/')

    def test_plain_http_is_redirected_without_answering(self):
        self.assertEqual(self.client.post('/runner/v1/hello/', headers={'Authorization': 'Bearer ' + TOKEN}).status_code, 301)

    def test_revoked_token(self):
        self.assertEqual(self.call('hello').json(),
                         {'runner': 'casa', 'accounts': [{'name': 'chat', 'provider': 'codex'}]})
        Runner.objects.update(token_sha256=None)
        self.assertEqual(self.call('hello').status_code, 401)

    def test_sync_replaces_inventory(self):
        body = {'version': '1', 'accounts': [{'name': 'a', 'provider': 'claude', 'ready': 'yes'}],
                'projects': [{'key': 'code/new', 'branch': '', 'commit': '', 'dirty': True}]}
        self.assertEqual(self.call('sync', body).status_code, 200)
        self.project.refresh_from_db()
        self.runner.refresh_from_db()
        self.assertFalse(self.project.available)
        self.assertFalse(self.runner.accounts.filter(ready=True).exists())
        self.assertTrue(self.runner.accounts.get(name='a').in_file)
        self.assertTrue(self.runner.online)
        new = self.runner.projects.get(key='code/new')
        self.assertEqual((new.dirty, new.enabled), (True, False))
        for bad in ({'key': ''}, {'key': 'a\nb'}, {'key': 'x' * 201}, 'text'):
            with self.subTest(bad=bad):
                self.assertEqual(self.call('sync', {**body, 'projects': [bad]}).status_code, 400)

    def test_sync_reports_accounts_programs_and_problems(self):
        body = {'version': '0.2.0', 'projects': [], 'max_minutes': 30, 'accounts': [
            {'name': 'personal', 'provider': 'claude', 'ready': True, 'in_file': True},
            {'name': 'chat', 'provider': 'codex', 'ready': True, 'in_file': False},
            {'name': 'borrada', 'provider': 'codex', 'ready': True, 'in_file': False}],
            'providers': [{'name': 'codex', 'version': '', 'models': [], 'sign_in': True}],
            'checks': [{'name': 'git', 'problem': 'no está'}]}
        Runner.objects.update(sync_wanted=True)
        reply = self.call('sync', body).json()
        self.assertEqual(reply['accounts'], [{'name': 'chat', 'provider': 'codex'}])
        self.runner.refresh_from_db()
        self.assertEqual((self.runner.max_minutes, self.runner.sync_wanted, len(self.runner.problems)), (30, False, 1))
        self.assertEqual(self.runner.accounts.filter(ready=True).count(), 2)
        self.assertFalse(self.runner.accounts.filter(name='borrada').exists())
        self.assertEqual(self.runner.accounts.get(name='personal').model, 'opus')
        for change in ({'max_minutes': 0}, {'max_minutes': '5'}, {'checks': 'x'}, {'providers': [{'name': 'x'}]},
                       {'accounts': [{'name': 'x', 'provider': 'sh'}]}):
            with self.subTest(change=change):
                self.assertEqual(self.call('sync', {**body, **change}).status_code, 400)

    def test_job_carries_the_agent_and_the_limits(self):
        Runner.objects.update(timeout_minutes=7, language='English')
        self.job(kind='ask', prompt='¿Qué es?', model='opus', effort='high', instructions='Eres Ana')
        job = self.call('claim').json()['job']
        self.assertEqual({key: job[key] for key in job if key != 'id'}, {
            'project': 'code/app', 'account': 'personal', 'kind': 'ask', 'model': 'opus', 'effort': 'high',
            'instructions': 'Eres Ana', 'prompt': '¿Qué es?', 'language': 'English', 'timeout_minutes': 7,
            'brief': '', 'max_used': {}, 'notes': '', 'turn': {}, 'known': [], 'decided': '', 'comments': '', 'thread': '', 'pictures': [], 'task': '', 'goal': '', 'room': 100_000})

    def reading(self, *used, ago=0, resets=3600):
        now = int(time.time())
        windows = [{'kind': kind, 'used': value, 'resets': now + resets} for kind, value in zip(('session', 'week'), used)]
        return {'version': '0.3.0', 'projects': [{'key': 'code/app', 'branch': '', 'commit': 'a' * 40}], 'accounts': [
            {'name': 'personal', 'provider': 'claude', 'ready': True, 'usage': {'windows': windows or None, 'at': now - ago}},
            {'name': 'chat', 'provider': 'codex', 'ready': True, 'in_file': False}]}

    def test_accepted_summary_travels_with_questions_only(self):
        Project.objects.update(card={**CARD, 'layout': [{'path': 'shop/', 'purpose': 'the site'}]})
        job = self.job(kind='ask', prompt='x')
        self.assertEqual(self.call('claim').json()['job']['brief'], 'Una web\nBuilt with: Django\nshop/: the site\n')
        Job.objects.filter(pk=job.pk).delete()
        self.job()
        self.assertEqual(self.call('claim').json()['job']['brief'], '')

    def test_work_waits_at_the_maximum_and_starts_when_it_renews(self):
        Account.objects.filter(name='personal').update(max_session=80, max_week=50)
        job = self.job(kind='ask', prompt='x')
        for used, starts in (((80, 10), False), ((10, 51), False), ((79, 49), True)):
            self.assertEqual(self.call('sync', self.reading(*used)).status_code, 200)
            reply = self.call('claim').json()['job']
            self.assertEqual(bool(reply), starts, used)
        self.assertEqual(reply['max_used'], {'session': 80, 'week': 50})
        self.assertEqual(self.call('hold', key=job.pk).status_code, 200)
        job.refresh_from_db()
        self.assertEqual((job.state, job.started), ('queued', None))
        # An old reading no longer holds once its window has started again. A recent one still does.
        self.call('sync', self.reading(95, 10, resets=-5))
        self.assertIsNone(self.call('claim').json()['job'])
        self.call('sync', self.reading(95, 10, ago=600, resets=-5))
        self.assertTrue(self.call('claim').json()['job'])

    def test_not_knowing_the_usage_holds_only_accounts_with_a_maximum(self):
        self.job()
        Account.objects.filter(name='personal').update(max_week=50)
        self.call('sync', self.reading())
        self.assertIsNone(self.call('claim').json()['job'])
        self.call('sync', self.reading(ago=600))  # Time to let the server ask again.
        self.assertTrue(self.call('claim').json()['job'])
        self.call('hold', key=Job.objects.get().pk)
        Account.objects.update(max_week=None)
        self.call('sync', self.reading())
        self.assertTrue(self.call('claim').json()['job'])

    def test_a_waiting_account_does_not_stop_the_others(self):
        Account.objects.filter(name='personal').update(max_session=1)
        self.call('sync', self.reading(50, 10))
        self.job()
        other = self.job(project=Project.objects.create(runner=self.runner, key='code/two', enabled=True), account='chat')
        self.assertEqual(self.call('claim').json()['job']['id'], str(other.pk))

    def test_a_job_stopped_while_it_was_being_held_ends(self):
        job = self.job(state='running', cancel_requested=True)
        self.call('hold', key=job.pk)
        job.refresh_from_db()
        self.assertEqual(job.state, 'cancelled')
        started = self.job(state='running')
        JobEvent.objects.create(job=started, seq=0, text='Copy')
        self.call('hold', key=started.pk)
        started.refresh_from_db()
        self.assertEqual(started.state, 'running')

    def test_usage_and_tokens_are_checked(self):
        good = self.reading(5, 5)
        for bad in ('x', {}, {'at': -1}, {'at': 1, 'windows': 'x'}, {'at': 1, 'windows': [{'kind': 'month', 'used': 1}]},
                    {'at': 1, 'windows': [{'kind': 'week', 'used': 101}]}, {'at': 1, 'windows': [{'kind': 'week', 'used': '1'}]},
                    {'at': 1, 'windows': [{'kind': 'week', 'used': 1}] * 2}, {'at': 2**40}):
            good['accounts'][0]['usage'] = bad
            with self.subTest(bad=bad):
                self.assertEqual(self.call('sync', good).status_code, 400)
        job = self.job(kind='ask', prompt='x', state='running')
        body = {'state': 'done', 'error': '', 'result': {'answer': 'sí'}}
        for bad in ('x', {}, {'input': -1, 'cached': 0, 'output': 0, 'model': ''}, {'input': 1, 'cached': 0, 'output': True, 'model': ''}):
            with self.subTest(bad=bad):
                self.assertEqual(self.call('finish', {**body, 'tokens': bad}, key=job.pk).status_code, 400)
        self.call('finish', {**body, 'tokens': {'input': 900, 'cached': 5000, 'output': 100, 'model': 'claude-x'}}, key=job.pk)
        job.refresh_from_db()
        self.assertEqual((job.tokens, job.tokens_cached, job.used_model), (1000, 5000, 'claude-x'))

    def test_paused_server_and_disabled_project_get_no_work(self):
        self.job()
        Runner.objects.update(paused=True)
        self.assertIsNone(self.call('claim').json()['job'])
        Runner.objects.update(paused=False)
        Project.objects.update(enabled=False)
        self.assertIsNone(self.call('claim').json()['job'])
        Project.objects.update(enabled=True)
        self.assertTrue(self.call('claim').json()['job'])

    def test_sign_in_is_handed_over_once_and_shows_only_the_provider(self):
        Account.objects.filter(pk=self.chat.pk).update(sign_in='requested', sign_in_at=timezone.now())
        Runner.objects.update(sync_wanted=True)
        self.assertEqual(self.call('claim').json(), {'job': None, 'sync': True, 'sign_in': None, 'folder': None, 'back': None, 'undo': None, 'join': None, 'send': None, 'read': None, 'key': None, 'check': None, 'soon': False})
        Runner.objects.update(sync_wanted=False)
        self.assertEqual([self.call('claim').json()['sign_in'] for _ in range(2)], ['chat', None])
        good = {'account': 'chat', 'state': 'waiting', 'link': 'https://auth.openai.com/codex/device', 'code': 'ABCD-12345'}
        for change in ({'link': 'https://auth.openai.com.evil.example/x'}, {'link': 'javascript:alert(1)'},
                       {'link': 'https://auth.openai.com/x\nhttps://evil.example'}, {'code': '<b>x</b>'},
                       {'account': 'personal'}, {'account': 'nadie'}, {'state': 'otro'}):
            with self.subTest(change=change):
                self.assertEqual(self.call('sign-in', {**good, **change}).status_code, 400)
        self.assertEqual(self.call('sign-in', good).status_code, 200)
        self.chat.refresh_from_db()
        self.assertEqual(self.chat.device, {'link': good['link'], 'code': 'ABCD-12345'})
        self.call('sign-in', {'account': 'chat', 'state': 'done'})
        self.chat.refresh_from_db()
        self.assertEqual((self.chat.ready, self.chat.sign_in, cache.get(self.chat.device_key)), (True, '', None))

    def test_one_job_at_a_time_and_no_silent_retry(self):
        job = self.job()
        self.assertEqual(self.call('claim').json()['job']['id'], str(job.pk))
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
        for name in ('events', 'hold', 'finish'):
            self.assertEqual(self.call(name, {'events': [], 'state': 'cancelled'}, 'z' * 43, key=job.pk).status_code, 400)
        job.refresh_from_db()
        self.assertEqual(job.state, 'running')

    def test_progress_repeats_and_cancellation(self):
        job = self.job(state='running')
        body = {'events': [{'seq': 0, 'text': 'Reads README.md'}]}
        self.assertEqual(self.call('events', body, key=job.pk).json(), {'cancel': False, 'sign_in': None, 'folder': None, 'back': None, 'undo': None, 'join': None, 'send': None, 'read': None, 'key': None, 'check': None, 'soon': False})
        Job.objects.update(cancel_requested=True)
        self.assertEqual(self.call('events', body, key=job.pk).json(), {'cancel': True, 'sign_in': None, 'folder': None, 'back': None, 'undo': None, 'join': None, 'send': None, 'read': None, 'key': None, 'check': None, 'soon': False})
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


class PairingTests(Base):
    """A new server has no token yet, so this route is only open while the owner allows it."""

    def offer(self, name='nuevo', token='n' * 43):
        return self.call('pair', {'name': name}, token)

    def test_closed_by_default(self):
        self.assertEqual(self.offer().status_code, 403)
        self.assertEqual(self.client.get(reverse('runner_api:pair'), secure=True).status_code, 405)

    def test_window_limits(self):
        cache.set(PAIRING, 'w', 900)
        for name, token in (('../x', 'n' * 43), ('', 'n' * 43), ('nuevo', 'corto'), ('nuevo', 'ñ' * 43)):
            with self.subTest(name=name, token=token):
                self.assertIn(self.offer(name, token.encode().decode('latin-1')).status_code, (400,))
        self.assertEqual(self.offer('casa').status_code, 409)
        codes = [self.offer().status_code for _ in range(PAIRING_MAX + 1)]
        self.assertEqual((codes[0], codes[-1]), (200, 403))
        self.assertEqual(self.call('hello', token='n' * 43).status_code, 401)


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
        self.request = reverse('runners:request', args=[self.project.pk])
        self.card = {'kind': 'card', 'agent': self.agent.pk}

    def unlock(self):
        session = self.client.session
        session['settings_unlocked_until'] = time.time() + 60
        session.save()

    def post(self, view, /, *args, **data):
        return self.client.post(reverse('runners:' + view, args=args), data, follow=True)

    def test_staff_only_and_csrf(self):
        self.assertEqual(Client().get('/runners/').status_code, 302)
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.staff)
        self.assertEqual(strict.post(self.request, self.card).status_code, 403)
        self.assertEqual(self.client.get(self.request).status_code, 405)

    def test_request_copies_the_agent_and_runs_once(self):
        other = Agent.objects.create(name='Sin cuenta lista', account=self.chat)
        for data in ({}, {'kind': 'card', 'agent': other.pk}, {'kind': 'card', 'agent': 'x'}, {'kind': 'card', 'agent': '٣'},
                     {'kind': 'shell', 'agent': self.agent.pk}, {'kind': 'ask', 'agent': self.agent.pk, 'prompt': ' '}):
            self.client.post(self.request, data)
        self.assertFalse(Job.objects.exists())
        for _ in range(2):
            self.client.post(self.request, {'kind': 'ask', 'agent': self.agent.pk, 'prompt': '¿Qué es <b>?'})
        job = Job.objects.get()
        self.assertEqual((job.agent, job.account, job.model, job.effort, job.instructions, job.requested_by),
                         ('Ana', 'personal', 'opus', 'high', 'Eres Ana', 'owner'))
        self.assertContains(self.client.get(self.page), 'See current work')
        self.assertContains(self.client.get(reverse('runners:job', args=[job.pk])), '¿Qué es &lt;b&gt;?')

    def test_no_work_for_disabled_projects_or_old_programs(self):
        Project.objects.update(enabled=False)
        self.client.post(self.request, self.card)
        self.assertContains(self.client.get(self.page), 'Enable it in Settings')
        Project.objects.update(enabled=True)
        Runner.objects.update(version='0.1.0')
        self.client.post(self.request, self.card)
        self.assertContains(self.client.get(self.page), 'install.sh')
        self.assertFalse(Job.objects.exists())

    def test_answer_is_plain_text(self):
        job = self.job(kind='ask', prompt='x', state='done', result={'answer': 'uno\n\n<script>alert(1)</script>'})
        page = self.client.get(reverse('runners:job', args=[job.pk]))
        self.assertContains(page, '&lt;script&gt;alert(1)')
        self.assertNotContains(page, '<script>alert(1)')
        self.client.post(reverse('runners:review', args=[job.pk]), {'decision': 'accept'})
        self.project.refresh_from_db()
        self.assertIsNone(self.project.card)

    def test_widening_access_needs_the_phone_code(self):
        hidden = Project.objects.create(runner=self.runner, key='code/otro', commit='b' * 40)
        attempts = (('enable', (hidden.pk,), {}), ('pair', (), {}), ('pair-code', (), {'code': 'X'}),
                    ('sign-in', (self.chat.pk,), {}),
                    ('account-add', (), {'runner': self.runner.pk, 'name': 'nueva', 'provider': 'codex'}))
        for view, args, data in attempts:
            with self.subTest(view=view):
                self.assertContains(self.post(view, *args, **data), 'Type the code from your phone first')
        hidden.refresh_from_db()
        self.chat.refresh_from_db()
        self.assertEqual((hidden.enabled, self.chat.sign_in, cache.get(PAIRING), Account.objects.count(), Change.objects.count()),
                         (False, '', None, 2, 0))

    @override_settings(MFA_ENCRYPTION_KEY=Fernet.generate_key().decode())
    def test_phone_code_works_once_and_expires(self):
        secret = generate_totp_secret()
        TOTP.activate(self.staff, secret)
        code = format_hotp_value(hotp_value(secret, int(time.time()) // 30))
        self.assertContains(self.post('confirm', code='000000' if code != '000000' else '111111'), 'Wrong or already used')
        self.assertNotContains(self.post('confirm', code=code), 'Wrong or already used')
        self.post('enable', self.project.pk)
        self.assertEqual(Change.objects.get().text, 'Project code/app enabled.')
        with patch('runners.confirm.time.time', return_value=time.time() + 700):
            self.assertContains(self.post('enable', self.project.pk), 'Type the code from your phone first')
        self.assertContains(self.post('confirm', code=code), 'already used')

    @override_settings(MFA_ENCRYPTION_KEY=Fernet.generate_key().decode())
    def test_phone_code_attempts_are_limited(self):
        TOTP.activate(self.staff, generate_totp_secret())
        pages = [self.post('confirm', code='abc') for _ in range(7)]
        self.assertContains(pages[-1], 'Too many attempts')

    def test_pairing_from_the_page_to_the_token(self):
        self.unlock()
        self.assertContains(self.post('pair'), 'runner/install.sh --office http://testserver')
        code = self.call('pair', {'name': 'nuevo'}, 'n' * 43).json()['code']
        self.assertEqual(self.call('hello', token='n' * 43).status_code, 401)
        self.assertContains(self.post('pair-code', code='ZZZZ-ZZZZ'), 'does not exist or has expired')
        self.assertContains(self.post('pair-code', code=' ' + code.lower()), 'Server nuevo connected')
        self.assertEqual(self.call('hello', token='n' * 43).json()['runner'], 'nuevo')
        self.assertContains(self.post('pair-code', code=code), 'does not exist or has expired')
        self.assertEqual(self.call('pair', {'name': 'x'}, 'm' * 43).status_code, 403)

    def test_revoked_server_can_pair_again_but_a_live_one_is_never_replaced(self):
        self.unlock()
        self.post('pair')
        self.post('revoke', self.runner.pk)
        code = self.call('pair', {'name': 'casa'}, 'n' * 43).json()['code']
        Runner.objects.update(token_sha256=digest(TOKEN))
        self.assertContains(self.post('pair-code', code=code), 'already exists')
        self.assertEqual(self.call('hello').status_code, 200)
        Runner.objects.update(token_sha256=None)
        self.post('pair-code', code=code)
        self.assertEqual(self.call('hello', token='n' * 43).json()['runner'], 'casa')
        self.assertEqual(Project.objects.get().runner, self.runner)

    def test_server_limits(self):
        for data in ({'timeout_minutes': '99'}, {'timeout_minutes': '0'}, {'timeout_minutes': '-1'}, {'language': 'a\nb'}):
            self.assertContains(self.post('runner', self.runner.pk, **data), 'Check the language')
        self.post('runner', self.runner.pk, timeout_minutes='9', language='English', paused='on')
        self.runner.refresh_from_db()
        self.assertEqual((self.runner.timeout_minutes, self.runner.language, self.runner.paused), (9, 'English', True))

    def test_disabling_a_project_stops_its_work(self):
        job = self.job()
        self.post('disable', self.project.pk)
        job.refresh_from_db()
        self.assertEqual(job.state, 'cancelled')
        self.assertNotContains(self.client.get('/runners/'), 'code/app')

    def test_accounts(self):
        self.unlock()
        for data in ({'name': 'a b', 'provider': 'codex'}, {'name': 'x', 'provider': 'sh'}, {'name': 'chat', 'provider': 'codex'}):
            self.post('account-add', runner=self.runner.pk, **data)
        self.assertEqual(Account.objects.count(), 2)
        self.post('account-add', runner=self.runner.pk, name='nueva', provider='codex')
        self.runner.refresh_from_db()
        self.assertTrue(self.runner.sync_wanted)
        self.assertContains(self.post('account', self.chat.pk, model='--x'), 'is not valid')
        self.post('account', self.chat.pk, model='gpt-test')
        self.chat.refresh_from_db()
        self.assertEqual(self.chat.model, 'gpt-test')
        self.post('account-delete', self.account.pk)
        self.post('account-delete', self.chat.pk)
        self.assertEqual(sorted(Account.objects.values_list('name', flat=True)), ['nueva', 'personal'])

    def test_each_part_has_its_own_tab(self):
        settings = reverse('runners:settings')
        for tab, own in (('servers', 'casa'), ('projects', 'id="projects"'), ('accounts', 'Provider accounts'), ('alerts', 'id="alerts"'), ('copies', 'id="copies"'), ('changes', 'id="changes"')):
            with self.subTest(tab=tab):
                page = self.client.get(settings, {'tab': tab})
                self.assertEqual(page.context['tab'], tab)
                self.assertContains(page, own)
                self.assertContains(page, 'aria-current="page"')
        self.assertEqual(self.client.get(settings, {'tab': 'made-up'}).context['tab'], 'servers')
        for tab in ('team', 'knowledge'):
            self.assertEqual(self.client.get(self.page, {'tab': tab}).context['tab'], tab)
        self.assertEqual(self.client.get(self.page).context['tab'], 'overview')

    def test_a_server_can_change_its_name(self):
        Runner.objects.create(name='other')
        for wrong in ('', 'two words', '<b>', 'other', 'x' * 41):
            self.assertContains(self.post('runner', self.runner.pk, name=wrong), 'Choose another name')
        self.assertContains(self.post('runner', self.runner.pk, name='Box-16.home'), 'Server casa is now called Box-16.home.')
        self.runner.refresh_from_db()
        self.assertEqual(self.runner.name, 'Box-16.home')
        self.assertEqual(self.call('claim').status_code, 200)  # It is known by its token, not by its name.

    def test_sign_in_from_the_page(self):
        self.unlock()
        self.assertContains(self.client.get('/runners/settings/?tab=accounts'), 'dch-runner login chat', count=0)
        self.post('sign-in', self.account.pk)
        self.account.refresh_from_db()
        self.assertEqual(self.account.sign_in, '')
        self.assertContains(self.post('sign-in', self.chat.pk), 'for the code…')
        self.call('sign-in', {'account': 'chat', 'state': 'waiting', 'link': 'https://auth.openai.com/codex/device',
                              'code': 'ABCD-12345'})
        self.assertContains(self.client.get('/runners/settings/?tab=accounts'), 'ABCD-12345')
        Account.objects.filter(pk=self.chat.pk).update(sign_in_at=timezone.now() - timezone.timedelta(minutes=20))
        self.assertNotContains(self.client.get('/runners/settings/?tab=accounts'), 'ABCD-12345')
        Account.objects.filter(pk=self.account.pk).update(ready=False)
        self.assertContains(self.client.get('/runners/settings/?tab=accounts'), 'dch-runner login personal')

    def test_agents(self):
        form = {'name': ' Beto  Dos ', 'account': self.chat.pk, 'model': '', 'effort': '', 'instructions': 'x'}
        for change in ({'name': ''}, {'name': 'Ana'}, {'account': 999}, {'model': '--x'}, {'effort': 'todo'},
                       {'instructions': 'x' * 4001}):
            with self.subTest(change=change):
                self.assertTrue(self.client.post(reverse('runners:agent-new'), {**form, **change}).context['form'].errors)
        self.client.post(reverse('runners:agent-new'), form)
        agent = Agent.objects.get(name='Beto Dos')
        self.assertContains(self.client.get('/runners/agents/'), 'Account not connected')
        self.client.post(reverse('runners:agent', args=[agent.pk]), {**form, 'model': 'gpt-test'})
        self.assertEqual(Agent.objects.get(pk=agent.pk).effective_model, 'gpt-test')
        self.post('agent-delete', agent.pk)
        self.assertEqual(Agent.objects.count(), 1)
        self.assertEqual(self.client.get('/agents/').url, '/runners/agents/')

    def test_team_from_templates(self):
        other = Project.objects.create(runner=self.runner, key='code/two', commit='a' * 40, enabled=True)
        address = reverse('runners:team', args=[self.project.pk])
        self.assertContains(self.client.get(self.page + '?tab=team'), 'Add from a template')
        self.client.post(address, {'account': self.account.pk, 'role': ['explorer', 'security', 'nope']})
        self.client.post(address, {'account': self.account.pk, 'role': ['explorer']})  # Twice adds nothing.
        self.client.post(reverse('runners:team', args=[other.pk]), {'account': self.chat.pk, 'role': ['explorer']})
        found = {(a.project, a.name): (a.model, a.effort, a.role) for a in Agent.objects.exclude(project=None)}
        # This account's program only offers opus, and nobody knows a light model for the other provider.
        self.assertEqual(found, {(self.project, 'Explorer'): ('', 'low', 'explorer'), (self.project, 'Security'): ('opus', 'high', 'security'),
                                 (other, 'Explorer'): ('', 'low', 'explorer')})
        for data in ({'account': self.account.pk}, {'role': ['planner']}, {'account': '9' * 5, 'role': ['planner']}):
            self.client.post(address, data)
        self.assertEqual(Agent.objects.count(), 4)
        page = self.client.get(self.page + '?tab=team')
        self.assertEqual([agent.name for agent in page.context['team']], ['Explorer', 'Security', 'Ana'])
        self.assertContains(page, 'They help on every project')

    def test_an_agent_only_works_on_its_project(self):
        other = Project.objects.create(runner=self.runner, key='code/two', commit='a' * 40, enabled=True)
        Agent.objects.filter(pk=self.agent.pk).update(project=other)
        self.client.post(reverse('runners:request', args=[self.project.pk]), {'kind': 'card', 'agent': self.agent.pk})
        self.assertFalse(Job.objects.exists())
        self.client.post(reverse('runners:request', args=[other.pk]), {'kind': 'card', 'agent': self.agent.pk})
        self.assertEqual(Job.objects.get().project, other)

    def test_agent_names_repeat_only_between_projects(self):
        other = Project.objects.create(runner=self.runner, key='code/two', enabled=True)
        new = reverse('runners:agent-new')
        data = {'name': 'Eva', 'account': self.account.pk, 'project': self.project.pk}
        for change, total in (({}, 2), ({}, 2), ({'project': other.pk}, 3), ({'project': ''}, 3), ({'name': 'Ana'}, 3)):
            self.client.post(new, {**data, **change})
            self.assertEqual(Agent.objects.count(), total, change)
        elsewhere = Runner.objects.create(name='taller', token_sha256='2' * 64)
        distant = Account.objects.create(runner=elsewhere, name='x', provider='claude')
        self.assertContains(self.client.post(new, {**data, 'name': 'Luz', 'account': distant.pk}), 'on another server')

    def test_maximum_and_usage_on_the_page(self):
        address = reverse('runners:account', args=[self.account.pk])
        settings = reverse('runners:settings')
        self.assertNotContains(self.client.get(settings + '?tab=accounts'), 'name="max_week"')
        now = timezone.now()
        Account.objects.filter(pk=self.account.pk).update(usage_at=now, usage=[
            {'kind': 'session', 'used': 82, 'resets': int(time.time()) + 3600}, {'kind': 'week', 'used': 26, 'resets': None}])
        for bad in ('0', '101', '-5', 'x', '5.5'):
            self.client.post(address, {'model': 'opus', 'max_session': bad})
            self.account.refresh_from_db()
            self.assertIsNone(self.account.max_session)
        self.client.post(address, {'model': 'opus', 'max_session': '80', 'max_week': ''})
        self.account.refresh_from_db()
        self.assertEqual((self.account.max_used, self.account.model), ({'session': 80}, 'opus'))
        self.assertEqual(Change.objects.first().text, 'Account personal: default model is opus, maximum: 5 hours 80%.')
        words = 'personal has used 82% of the 5 hours and your maximum is 80%. It starts again at'
        job = self.job()
        for page in (settings + '?tab=accounts', reverse('runners:job', args=[job.pk]), self.page, '/'):
            self.assertContains(self.client.get(page), words)
        self.assertContains(self.client.get('/'), 'Plan usage')

    def test_tokens_of_the_week(self):
        now = timezone.now()
        for days, tokens in ((1, 12_000), (2, None), (9, 50_000)):
            self.job(state='done', agent='Ana', started=now, finished=now - timezone.timedelta(days=days),
                     tokens_in=tokens, tokens_cached=tokens, tokens_out=tokens and 400, result=CARD)
        for page in (self.page + '?tab=team', reverse('runners:agents')):
            self.assertContains(self.client.get(page), '12k tokens in 2 requests (1 did not report tokens)')
        self.assertContains(self.client.get(reverse('runners:job', args=[Job.objects.filter(tokens_in=None).get().pk])),
                            'did not say how many tokens')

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
        self.assertContains(self.client.get(self.page + '?tab=knowledge'), 'From an earlier commit')

    def test_cancel(self):
        queued = self.job()
        self.client.post(reverse('runners:cancel', args=[queued.pk]))
        running = self.job(state='running')
        self.client.post(reverse('runners:cancel', args=[running.pk]))
        queued.refresh_from_db()
        running.refresh_from_db()
        self.assertEqual((queued.state, running.state, running.cancel_requested), ('cancelled', 'running', True))
        self.assertContains(self.client.get(reverse('runners:job', args=[running.pk])), 'Stopping…')


@isolated_views
class RelayTests(Base):
    """Agents in turns, from the owner's approval to the answer. The gate is off and the runner is a direct call."""
    NOTE = {'summary': 'Orders live in shop/orders.py', 'files': ['shop/orders.py:12'], 'open': ['Who may cancel?']}

    def setUp(self):
        super().setUp()
        Runner.objects.update(version='0.4.0', last_seen=timezone.now())
        self.client.force_login(self.staff)
        self.second = Agent.objects.create(name='Eva', account=self.account, project=self.project, role='planner', effort='low')
        self.page = reverse('runners:project', args=[self.project.pk])

    def send(self, steps=None, **data):
        steps = steps or [self.agent, self.second]
        turns = {f'step{number}': agent.pk for number, agent in enumerate(steps, 1)}
        return self.client.post(reverse('runners:request', args=[self.project.pk]), {
            'kind': 'relay', 'prompt': 'How do orders work?', 'max_tokens': '100000', **turns, **data}, follow=True)

    def act(self, name, relay):
        return self.client.post(reverse('runners:' + name, args=[relay.pk]), follow=True)

    def work(self, state='done', result=None, tokens=(1000, 0, 100), **values):
        """The runner takes the next job and reports it. Returns what it received."""
        job = self.call('claim').json()['job']
        body = {'state': state, 'result': result or (self.NOTE if job['kind'] == 'note' else {'answer': 'It works **so**'}), **values}
        if tokens:
            body['tokens'] = dict(zip(('input', 'cached', 'output'), tokens))
        self.assertEqual(self.call('finish', body, key=job['id']).status_code, 200)
        return job

    def test_each_agent_gets_the_notes_and_the_last_one_answers(self):
        Project.objects.update(card=CARD)
        third = Agent.objects.create(name='Leo', account=self.account)
        self.assertContains(self.send([self.agent, self.second, third]), 'Starting in a few seconds')
        relay = Relay.objects.get()
        # What was approved stays, whatever happens to the agent meanwhile.
        Agent.objects.filter(pk=self.second.pk).update(name='Other', effort='max', instructions='Changed')
        first, middle, last = self.work(), self.work(), self.work()
        self.assertEqual([first['kind'], middle['kind'], last['kind']], ['note', 'note', 'ask'])
        self.assertEqual((first['notes'], first['turn']), ('', {'step': 1, 'steps': 3, 'before': '', 'after': 'Eva'}))
        self.assertEqual((middle['effort'], middle['instructions'], middle['turn']['before']), ('low', '', 'Ana'))
        self.assertEqual(middle['notes'], '1. Ana\nOrders live in shop/orders.py\nFiles: shop/orders.py:12\nMissing or doubtful: Who may cancel?')
        self.assertIn('2. Eva', last['notes'])
        self.assertIn('Una web', last['brief'])
        self.assertEqual({job['prompt'] for job in (first, middle, last)}, {'How do orders work?'})
        self.assertIsNone(self.call('claim').json()['job'])
        self.assertEqual((relay.state, relay.used, relay.names), ('done', (3300, 0), 'Ana → Eva → Leo'))
        page = self.client.get(reverse('runners:relay', args=[relay.pk]))
        for words in ('<strong>so</strong>', 'Who may cancel?', '3.3k of 100k tokens used', 'Ask again in a new thread'):
            self.assertContains(page, words)

    def test_what_cannot_start(self):
        offline = Agent.objects.create(name='Out', account=self.chat)
        for data, words in (({'step2': ''}, 'at least two'), ({'step2': offline.pk}, 'not available'), ({'step2': '٣'}, 'not available'),
                            ({'prompt': ' '}, 'Write the request'), ({'max_tokens': ''}, 'one of the maximums'), ({'max_tokens': '9'}, 'one of the maximums')):
            with self.subTest(data=data):
                self.assertContains(self.send(**data), words)
        Runner.objects.update(version='0.3.0')
        self.assertContains(self.send(), 'too old')
        self.assertContains(self.client.get(self.page), 'update the program on casa')
        self.assertEqual((Relay.objects.count(), Job.objects.count()), (0, 0))

    def test_it_waits_when_the_owner_wants_to_read_each_note(self):
        self.send(review='on')
        relay = Relay.objects.get()
        self.work()
        self.assertIsNone(self.call('claim').json()['job'])
        self.assertContains(self.client.get(reverse('runners:relay', args=[relay.pk])), 'Continue with Eva')
        self.assertContains(self.client.get(self.page), 'Read and decide')
        home = self.client.get('/')
        self.assertContains(home, 'are waiting for you')
        listed = self.client.get('/tasks/?status=review')
        self.assertContains(listed, 'Waiting for you')
        self.assertContains(listed, 'To review <b class="dc-badge">1</b>')
        self.act('relay-continue', relay)
        self.act('relay-continue', relay)
        self.assertEqual(relay.jobs.count(), 2)
        self.assertIn('Orders live in', self.work()['notes'])
        self.assertEqual(Relay.objects.get().state, 'done')

    def test_the_maximum_stops_the_next_agent(self):
        self.send(max_tokens='50000')
        self.work(tokens=(49_000, 900_000, 1000))
        relay = Relay.objects.get()
        self.assertEqual((relay.state, relay.hold), ('waiting', 'budget'))
        page = self.act('relay-end', relay)
        self.assertContains(page, 'You ended it here')
        self.assertContains(self.act('relay-continue', relay), 'nothing to continue')
        self.assertEqual((relay.jobs.count(), Relay.objects.get().state), (1, 'stopped'))
        self.assertNotContains(self.client.get('/'), 'are waiting for you')

    def test_unknown_use_asks_the_owner(self):
        self.send()
        self.work(tokens=None)
        self.assertEqual(Relay.objects.get().hold, 'unknown')

    def test_a_failure_or_a_stop_keeps_the_notes(self):
        self.send()
        relay = Relay.objects.get()
        self.work()
        self.work('failed', error='limit', result={})
        self.assertIsNone(self.call('claim').json()['job'])
        page = self.client.get(reverse('runners:relay', args=[relay.pk]))
        self.assertContains(page, 'Could not finish.')
        self.assertContains(page, 'Try again with Eva')
        Account.objects.filter(name='personal').update(ready=False)
        self.assertContains(self.act('relay-continue', relay), 'not available right now')
        Account.objects.filter(name='personal').update(ready=True)
        self.act('relay-continue', relay)
        again = relay.jobs.first()
        self.assertEqual((again.step, again.kind), (2, 'ask'))
        self.client.post(reverse('runners:cancel', args=[again.pk]))
        self.assertEqual(Relay.objects.get().state, 'stopped')
        self.act('relay-continue', relay)
        self.assertIn('Orders live in', self.work()['notes'])
        self.assertEqual(Relay.objects.get().state, 'done')

    def test_a_stop_that_arrives_late_starts_nothing(self):
        self.send()
        job = self.call('claim').json()['job']
        self.client.post(reverse('runners:cancel', args=[job['id']]))
        self.call('finish', {'state': 'done', 'result': self.NOTE, 'tokens': {'input': 1, 'cached': 0, 'output': 1}}, key=job['id'])
        relay = Relay.objects.get()
        self.assertEqual((relay.jobs.count(), relay.state, relay.next_agent), (1, 'stopped', 'Eva'))

    def test_reporting_twice_starts_one_agent(self):
        self.send()
        job = self.work()
        self.call('finish', {'state': 'done', 'result': self.NOTE}, key=job['id'])
        self.assertEqual(Job.objects.count(), 2)

    def test_lists_show_one_entry_and_repeating_keeps_the_order(self):
        self.send([self.second, self.agent], max_tokens='200000', review='on')
        relay = Relay.objects.get()
        self.work()
        self.act('relay-continue', relay)
        self.work()
        for address in ('/tasks/', self.page):
            self.assertContains(self.client.get(address), reverse('runners:relay', args=[relay.pk]), msg_prefix=address)
        self.assertContains(self.client.get('/tasks/'), 'All 1<')
        self.assertContains(self.client.get('/conversations/'), 'It works')
        page = self.client.get(self.page + f'?repeat={relay.last.pk}')
        self.assertEqual(page.context['steps'], [(1, self.second.pk), (2, self.agent.pk), (3, None), (4, None)])
        self.assertEqual(page.context['budget'], 200_000)
        step = self.client.get(reverse('runners:job', args=[relay.jobs.last().pk]))
        self.assertContains(step, 'Step 1 of 2')
        self.assertContains(step, 'Who may cancel?')

    def test_a_usual_order_is_offered_when_the_team_can_do_it(self):
        self.assertEqual(self.client.get(self.page).context['recipes'], [])
        reader = Agent.objects.create(name='Explorer', account=self.account, project=self.project, role='explorer')
        page = self.client.get(self.page)
        self.assertEqual([name for name, _ in page.context['recipes']], ['Understand and plan'])
        self.assertEqual(page.context['steps'][:2], [(1, reader.pk), (2, self.second.pk)])

    def test_only_staff_and_only_with_the_button(self):
        self.send(review='on')
        relay = Relay.objects.get()
        for name in ('relay', 'relay-continue', 'relay-end'):
            address = reverse('runners:' + name, args=[relay.pk])
            self.assertEqual(Client().post(address).status_code, 302)
            self.assertEqual(self.client.get(address).status_code, 200 if name == 'relay' else 405)

    def test_notes_are_short_and_checked(self):
        note = clean_note({'summary': 'x' * 9000, 'files': ['a', ' ', *['b' * 500] * 40], 'open': []})
        self.assertLessEqual(len(note['summary']), 1401)
        self.assertEqual((len(note['files']), note['open']), (12, []))
        for bad in (None, {}, {**self.NOTE, 'files': 'x'}, {**self.NOTE, 'open': [1]}, {**self.NOTE, 'summary': ' '}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                clean_note(bad)


@isolated_views
class AccountTests(Base):
    """Several accounts, also from different providers, and who uses each one."""

    def setUp(self):
        super().setUp()
        Runner.objects.update(version='0.8.0', last_seen=timezone.now(), providers=[
            {'name': 'claude', 'version': '2', 'models': ['opus', 'sonnet', 'haiku'], 'sign_in': False},
            {'name': 'codex', 'version': '1', 'sign_in': True,
             'models': ['gpt-6.3-astra', 'gpt-6.2-sol', 'gpt-6-astra', 'gpt-6-luna', 'gpt-5.6-luna']}])
        self.runner.refresh_from_db()
        self.client.force_login(self.staff)
        self.chat = Account.objects.create(runner=self.runner, name='openai', provider='codex', ready=True)

    def move(self, source, **data):
        return self.client.post(reverse('runners:account-move', args=[source.pk]), data, follow=True)

    def test_templates_choose_the_same_level_on_each_provider(self):
        self.client.post(reverse('runners:set-up', args=[self.project.pk]), {'account': self.chat.pk})
        self.assertEqual(dict(self.project.agents.values_list('post', 'model')), {'manager': 'gpt-6-luna', 'head': 'gpt-6.2-sol'})

    def test_agents_move_with_a_model_of_the_same_level(self):
        for name, model, project in (('Light', 'haiku', self.project), ('Strong', 'opus', self.project), ('Own', 'claude-x', self.project),
                                     ('Shared', 'sonnet', None), ('Plain', '', None)):
            Agent.objects.create(name=name, model=model, project=project, account=self.account, effort='high')
        page = self.client.get(reverse('runners:settings') + '?tab=accounts')
        self.assertContains(page, 'Move agents to another account')
        self.assertContains(page, 'Create an agent with this account')
        self.assertContains(self.move(self.account, to=self.chat.pk, project=self.project.pk), 'Now on the openai account: ')
        self.assertEqual(dict(self.chat.agents.values_list('name', 'model')), {'Light': 'gpt-6-luna', 'Strong': 'gpt-6.3-astra', 'Own': ''})
        self.assertEqual(set(self.account.agents.values_list('name', flat=True)) & {'Shared', 'Plain'}, {'Shared', 'Plain'})
        self.move(self.account, to=self.chat.pk, project='shared')
        self.assertEqual(Agent.objects.get(name='Shared').model, 'gpt-6.2-sol')
        self.move(self.chat, to=self.account.pk)
        self.assertFalse(self.chat.agents.exists())
        self.assertEqual((Agent.objects.get(name='Strong').model, Agent.objects.get(name='Strong').effort), ('opus', 'high'))

    def test_the_same_provider_keeps_the_model(self):
        second = Account.objects.create(runner=self.runner, name='second', provider='claude', ready=True)
        Agent.objects.create(name='Own', model='claude-x', project=self.project, account=self.account)
        self.move(self.account, to=second.pk)
        self.assertEqual(second.agents.get(name='Own').model, 'claude-x')

    def test_nothing_moves_to_another_server_or_to_itself(self):
        Agent.objects.create(name='One', project=self.project, account=self.account)
        far = Account.objects.create(runner=Runner.objects.create(name='far'), name='far', provider='claude')
        for data in ({'to': far.pk}, {'to': self.account.pk}, {'to': ''}, {'to': 'x'}, {}, {'to': self.chat.pk, 'project': 999}):
            self.assertContains(self.move(self.account, **data), 'Choose another account')
        self.assertEqual(Agent.objects.get(name='One').account, self.account)
        self.client.logout()
        self.move(self.account, to=self.chat.pk)
        self.assertEqual(Agent.objects.get(name='One').account, self.account)

    def test_a_new_account_starts_with_the_usual_maximum(self):
        with patch('runners.confirm.unlocked', return_value=True):
            self.client.post(reverse('runners:account-add'), {'runner': self.runner.pk, 'name': 'work', 'provider': 'codex'})
        self.assertEqual(Account.objects.get(name='work').max_used, {'session': 80, 'week': 80})


@isolated_views
class GoalTests(Base):
    """The owner writes goals, says when each criterion is met, and agents receive them."""

    def setUp(self):
        super().setUp()
        Runner.objects.update(version='0.7.0', last_seen=timezone.now(), providers=[{'name': 'claude', 'version': '2', 'models': ['sonnet', 'haiku'], 'sign_in': False}])
        self.client.force_login(self.staff)
        self.post('set-up', self.project.pk, account=self.account.pk)

    def post(self, view, /, *args, **data):
        return self.client.post(reverse('runners:' + view, args=args), data, follow=True)

    def goal(self, title='Cancel orders', criteria='A button\n\nStock comes back\nA button', **data):
        self.post('goal-add', self.project.pk, title=title, criteria=criteria, **data)
        return Goal.objects.get(title=title)

    def test_from_the_first_word_to_done(self):
        goal = self.goal(why='They write to us')
        self.assertEqual([item.text for item in goal.criteria.all()], ['A button', 'Stock comes back'])
        self.assertContains(self.post('goal-move', goal.pk, state='done'), 'Some criteria are not met')
        for item in goal.criteria.all():
            self.post('criterion', item.pk)
        self.assertContains(self.client.get(reverse('runners:goals')), '2 of 2 criteria met')
        self.post('goal-move', goal.pk, state='done')
        goal = Goal.objects.get()
        self.assertEqual((goal.state, bool(goal.finished), goal.percent), ('done', True, 100))
        # Something is missing again, so it is open again.
        self.post('criterion', goal.criteria.first().pk)
        goal = Goal.objects.get()
        self.assertEqual((goal.state, goal.finished, goal.met), ('active', None, 1))
        self.post('criterion', goal.criteria.first().pk, action='remove')
        self.post('criteria', goal.pk, text='\n'.join(map(str, range(20))))
        self.assertEqual(goal.criteria.count(), 12)
        self.post('goal-save', goal.pk, title='Other', why='')
        self.assertContains(self.post('goal-save', goal.pk, title=' '), 'Give the goal a title')
        self.assertEqual(Goal.objects.get().title, 'Other')
        self.assertContains(self.post('goal-remove', goal.pk), 'Goal removed: Other')
        self.assertFalse(Goal.objects.exists())

    def test_order(self):
        first, second, third = (self.goal(title) for title in ('One', 'Two', 'Three'))
        self.post('goal-move', third.pk, state='earlier')
        self.assertEqual([goal.title for goal in goals.of(self.project)], ['One', 'Three', 'Two'])
        self.post('goal-move', second.pk, state='active')
        self.post('goal-move', first.pk, state='earlier')  # It is already the first one planned.
        self.assertEqual([goal.title for goal in goals.of(self.project)], ['Two', 'One', 'Three'])

    def test_agents_receive_the_goal_and_the_manager_all_of_them(self):
        goal, other = self.goal(why='They write to us'), self.goal('Faster home')
        self.post('criterion', goal.criteria.first().pk)
        page = self.post('talk', self.project.pk, prompt='What is missing?', goal=goal.pk)
        self.assertContains(page, f'<dt>Goal</dt><dd><a href="{reverse("runners:goal", args=[goal.pk])}">')
        self.assertEqual(Goal.objects.get(pk=goal.pk).state, 'active')
        self.assertContains(self.client.get(reverse('runners:goals')), 'is about to start')
        job = self.call('claim').json()['job']
        self.assertEqual(job['goal'], 'Cancel orders\nWhy: They write to us\nAccepted when:\n- (met) A button\n- Stock comes back')
        self.assertEqual(job['goals'], '- Cancel orders: in progress, 1 of 2 criteria met. Missing: Stock comes back\n- Faster home: planned, 0 of 2 criteria met')
        self.call('finish', {'state': 'done', 'tokens': {'input': 1, 'cached': 0, 'output': 1}, 'result': {
            'action': 'answer', 'answer': 'x', 'question': '', 'options': [], 'suggestion': '', 'learned': []}}, key=job['id'])
        self.assertContains(self.client.get(reverse('runners:goal', args=[goal.pk])), 'What is missing?')
        self.assertContains(self.client.get(reverse('runners:project', args=[self.project.pk])), 'Faster home')
        self.post('goal-remove', goal.pk)
        self.assertIsNone(Relay.objects.get().goal)  # The work stays.
        # A goal of another project is not accepted.
        far = Goal.objects.create(project=Project.objects.create(runner=self.runner, key='code/far'), title='Far')
        self.post('talk', self.project.pk, prompt='x', goal=far.pk)
        self.assertIsNone(Relay.objects.first().goal)

    def test_open_questions_and_written_decisions(self):
        question = Entry.objects.create(project=self.project, kind='question', author='Roadmap', text='Is Codex included?', options=['Yes', 'No'], suggestion='No')
        self.assertContains(self.client.get('/'), 'needs a decision from you')
        self.assertContains(self.client.get(reverse('runners:questions')), 'nothing is stopped by it')
        self.post('answer', question.pk, option='No')
        self.assertContains(self.client.get(reverse('runners:questions') + '?tab=answered'), 'You: No')
        self.assertContains(self.post('answer', question.pk, option='Yes'), 'already answered')
        self.assertContains(self.post('decide', project=self.project.pk), 'Write the decision first')
        self.assertContains(self.post('decide', project=self.project.pk, text='Prices include taxes'), 'Prices include taxes')
        self.job(kind='ask', prompt='x')
        self.assertEqual(self.call('claim').json()['job']['decided'], '- Prices include taxes\n- Is Codex included? -> No')

    def test_the_timeline_goes_straight_to_the_only_project(self):
        page = reverse('runners:timeline')
        self.assertRedirects(self.client.get(page), reverse('runners:history', args=[self.project.pk]))
        Project.objects.create(runner=self.runner, key='code/far', enabled=True)
        self.assertContains(self.client.get(page), 'Choose a project')

    def test_the_old_agent_api_is_gone(self):
        for path in ('/agent-api/', '/api/v1/projects/ui/', '/stories/', '/sprints/', '/private/projects/ui/stories/x/evidence/'):
            self.assertEqual(self.client.get(path).status_code, 404, path)


@isolated_views
class HistoryTests(Base):
    """Branches and changes arrive from the server and are only shown."""
    A, B, C, D = ('a' * 40, 'b' * 40, 'c' * 40, 'd' * 40)

    def picture(self, **changes):
        def commit(key, parents, subject, **more):
            return {'id': key, 'parents': parents, 'time': int(timezone.now().timestamp()) - 9, 'author': 'Sam', 'helpers': [], 'subject': subject, 'unsent': False, **more}

        def branch(name, key, ahead=0, **more):
            return {'name': name, 'commit': key, 'here': True, 'ahead': ahead, 'behind': 0, 'unsent': 0, 'inside': '', **more}
        return {'branch': 'new', 'base': 'main', 'base_commit': self.B, 'remote': 'GitHub', 'changed': 2, 'more': False,
                'branches': [branch('new', self.D, 2, unsent=1), branch('step', self.C, 1, inside='new'), branch('main', self.B), branch('old', self.A)],
                'commits': [commit(self.D, [self.C], '<b>Last</b>', unsent=True, helpers=['Claude']), commit(self.C, [self.A], 'Step'),
                            commit(self.B, [self.A], 'Main'), commit(self.A, [], 'First')], **changes}

    def send(self, status=200, project=None, **changes):
        self.assertEqual(self.call('history', {'project': project or self.project.key, 'mark': 'm1', 'history': self.picture(**changes)}).status_code, status)

    def test_from_the_server_to_the_screen(self):
        self.client.force_login(self.staff)
        page = reverse('runners:history', args=[self.project.pk])
        self.assertContains(self.client.get(page), 'Nothing received yet')
        reply = self.call('sync', {'version': '0.6.0', 'accounts': [], 'projects': [{'key': self.project.key, 'commit': 'a' * 40}]}).json()
        self.assertEqual(reply['history'], {self.project.key: ''})
        self.send()
        html = self.client.get(page)
        for words in ('&lt;b&gt;Last&lt;/b&gt;', 'Sam with Claude', 'Not on GitHub', '2 files', 'all of it is in new', 'Included in another branch (1)', 'Already in main (1)', 'Today'):
            self.assertContains(html, words)
        self.assertContains(self.client.get(reverse('runners:project', args=[self.project.pk])), 'See branches')
        reply = self.call('sync', {'version': '0.6.0', 'accounts': [], 'projects': [{'key': self.project.key, 'commit': 'a' * 40}]}).json()
        self.assertEqual(reply['history'], {self.project.key: 'm1'})
        self.assertEqual(Client().get(page).status_code, 302)

    def test_only_enabled_projects_and_clean_values(self):
        commits = self.picture()['commits']
        for bad in ({'changed': -1}, {'base_commit': 'x' * 40}, {'commits': [{**commits[0], 'parents': ['../x']}]}, {'commits': commits * 40},
                    {'branches': [{'name': 'a\x00', 'commit': self.A}]}, {'commits': [{**commits[0], 'time': '1'}]}):
            with self.subTest(bad=str(bad)[:60]):
                self.send(400, **bad)
        self.send(400, project='code/other')
        Project.objects.update(enabled=False)
        self.send(400)
        self.assertEqual(self.call('sync', {'version': '0.6.0', 'accounts': [], 'projects': [{'key': self.project.key}]}).json()['history'], {})

    def test_the_lines_join_where_the_work_does(self):
        rows, _ = git_history.draw(self.picture()['commits'], self.B)
        self.assertEqual([row['lane'] for row in rows], [1, 1, 0, 0])
        # The branch comes down beside the main one and ends at the change they share.
        self.assertEqual([len(row['lines']) for row in rows], [1, 2, 2, 2])
        joined = [{'id': 'e' * 40, 'parents': [self.B, self.D]}, *self.picture()['commits']]
        rows, width = git_history.draw(joined, 'e' * 40)
        self.assertEqual([row['lane'] for row in rows], [0, 1, 1, 0, 0])
        many = [{'id': f'{n:040x}', 'parents': ['f' * 40]} for n in range(30)]
        rows, width = git_history.draw(many, '')
        self.assertLessEqual(width, 100)
        self.assertEqual(git_history.draw([], ''), ([], git_history.draw([], '')[1]))


@isolated_views
class StartTests(Base):
    """A new project, or a link to an old one, asked for from the web."""
    PLACES = {'folder': 'mine', 'existing': ['site', 'work/api']}

    def setUp(self):
        super().setUp()
        Runner.objects.update(places=self.PLACES, last_seen=timezone.now())
        self.client.force_login(self.staff)
        self.page = reverse('runners:project-new')

    def unlock(self):
        session = self.client.session
        session['settings_unlocked_until'] = time.time() + 60
        session.save()

    def ask(self, kind='new', **data):
        return self.client.post(self.page, {'kind': kind, 'runner': self.runner.pk, 'name': 'shop', **data}, follow=True)

    def sync(self, *keys, places=PLACES, version='0.9.0', **more):
        return self.call('sync', {'version': version, 'accounts': [], 'places': places, **more,
                                  'projects': [{'key': key, 'branch': 'main', 'commit': 'c' * 40} for key in ('code/app', *keys)]})

    def test_it_needs_the_phone_code(self):
        self.assertContains(self.client.get(self.page), 'type the code from your')
        self.assertContains(self.ask(), 'Type the code from your phone first')
        self.assertFalse(Start.objects.exists())
        self.assertEqual(Client().get(self.page).status_code, 302)
        done = self.client.post(reverse('runners:confirm'), {'code': '1', 'next': 'project-new'})
        self.assertEqual(done.url, self.page)

    def test_a_new_project_from_the_web_to_the_team(self):
        self.unlock()
        self.assertContains(self.ask(about='Sells <b>things</b>'), 'Waiting')
        self.assertContains(self.ask(), 'already a project called shop')
        reply = self.call('claim').json()
        self.assertEqual({**reply['folder'], 'id': 0}, {'id': 0, 'kind': 'new', 'name': 'shop', 'about': 'Sells <b>things</b>', 'source': ''})
        self.assertIsNone(self.call('claim').json()['folder'])  # It is handed over once.
        self.sync('mine/other')
        self.assertContains(self.client.get(self.page), 'In progress')
        self.sync('mine/other', 'mine/shop')
        found = Project.objects.get(key='mine/shop')
        self.assertTrue(found.usable)
        self.assertFalse(Project.objects.get(key='mine/other').enabled)  # Nobody asked for that one.
        self.assertContains(self.client.get(self.page), reverse('runners:project', args=[found.pk]))
        self.assertContains(self.ask(), 'already a project called shop')

    def test_only_a_project_the_server_offered_can_be_linked(self):
        self.unlock()
        for source in ('', '/etc', '../site', 'other'):
            self.assertContains(self.ask('link', source=source), 'Choose one of the projects')
        self.ask('link', source='work/api', name='')
        self.assertEqual(self.call('claim').json()['folder']['source'], 'work/api')
        self.sync('mine/api')
        self.assertTrue(Project.objects.get(key='mine/api').enabled)

    def test_only_a_repository_that_the_key_shows_can_be_brought(self):
        self.unlock()
        self.assertContains(self.client.get(self.page), 'is not connected to GitHub')
        self.assertContains(self.ask('github', source='me/shop'), 'Choose one of the repositories')
        for bad in ('x', {'repos': 3}, {'repos': [], 'ends': 'soon', 'problem': ''}, {'repos': [{'name': '../x'}], 'ends': '', 'problem': ''},
                    {'repos': [{'name': 'a/b'}] * 301, 'ends': '', 'problem': ''}):
            with self.subTest(bad=str(bad)[:40]):
                self.assertEqual(self.sync(github=bad).status_code, 400)
        self.assertEqual(self.sync(github={'repos': [{'name': 'me/my-shop', 'private': True}, {'name': 'me/open'}], 'ends': '2027-12-31', 'problem': ''}).status_code, 200)
        page = self.client.get(self.page)
        self.assertContains(page, '>me/my-shop</option>')
        self.assertContains(page, '>me/open (public)</option>')
        self.assertContains(self.ask('github', source='me/other'), 'Choose one of the repositories')
        self.ask('github', source='me/my-shop', name='')
        order = self.call('claim').json()['folder']
        self.assertEqual((order['kind'], order['name'], order['source']), ('github', 'my-shop', 'me/my-shop'))
        Start.objects.update(created=timezone.now() - timezone.timedelta(minutes=15))
        self.assertContains(self.client.get(self.page), 'In progress')  # A large one takes its time.
        self.sync('mine/my-shop')
        self.assertTrue(Project.objects.get(key='mine/my-shop').usable)
        self.assertContains(self.client.get(self.page), 'is not connected to GitHub')  # The key is gone, and the list with it.

    def test_how_to_connect_github(self):
        settings = reverse('runners:settings') + '?tab=servers'
        self.assertNotContains(self.client.get(settings), 'dch-runner github')  # Its program does not know how yet.
        Runner.objects.update(version='0.18.0')
        self.assertContains(self.client.get(settings), 'contents=write')
        self.sync(version='0.18.0', github={'repos': [{'name': 'me/a'}], 'ends': '2027-12-31', 'problem': ''})
        page = self.client.get(settings)
        self.assertContains(page, '1 repository · the key ends on 2027-12-31')
        self.assertNotContains(page, 'dch-runner github')
        self.sync(version='0.18.0', github={'repos': [], 'ends': '', 'problem': 'GitHub does not accept the key any more.'})
        self.assertContains(self.client.get(settings), 'dch-runner github')

    def test_what_the_server_could_not_do(self):
        self.unlock()
        self.ask()
        key = self.call('claim').json()['folder']['id']
        self.assertEqual(self.call('folders', {'id': key, 'error': 'There is already something called shop.'}).status_code, 200)
        self.assertContains(self.client.get(self.page), 'already something called shop')
        self.sync('mine/shop')
        self.assertFalse(Project.objects.get(key='mine/shop').enabled)
        self.client.post(reverse('runners:start-dismiss', args=[key]))
        self.assertFalse(Start.objects.exists())
        self.ask(name='two')
        waiting = Start.objects.get()
        self.client.post(reverse('runners:start-dismiss', args=[waiting.pk]))
        self.assertTrue(Start.objects.exists())  # Still on its way.
        self.call('claim')
        Start.objects.update(created=timezone.now() - timezone.timedelta(minutes=6))
        self.assertContains(self.client.get(self.page), 'did not answer')

    def test_bad_names_and_servers_without_a_folder(self):
        self.unlock()
        for name in ('', 'a b', '../x', '.git', 'x' * 41):
            with self.subTest(name=name):
                self.assertContains(self.ask(name=name), 'without spaces')
        for bad in ('x', {'folder': 'a'}, {'folder': 'a', 'existing': [3]}, {'folder': 'a', 'existing': ['x'] * 201}):
            with self.subTest(bad=str(bad)[:30]):
                self.assertEqual(self.sync(places=bad).status_code, 400)
        self.sync(places=None)
        self.assertContains(self.client.get(self.page), 'dch-runner projects ~/projects')
        self.assertContains(self.ask(), 'cannot start projects')

    def test_the_team_studies_it_first(self):
        page = reverse('runners:project', args=[self.project.pk])
        self.assertNotContains(self.client.get(page), 'Study the project')
        self.client.post(reverse('runners:set-up', args=[self.project.pk]), {'account': self.account.pk})
        self.assertContains(self.client.get(page), 'Study the project')
        self.client.post(reverse('runners:request', args=[self.project.pk]), {'kind': 'card'})
        self.assertEqual(Job.objects.get().kind, 'card')
        self.assertNotContains(self.client.get(page), 'Study the project')


@isolated_views
class OfficeCase(Base):
    """A project with its manager and one department, and a runner that is a direct call."""
    BLANK = {'answer': '', 'question': '', 'options': [], 'suggestion': '', 'learned': []}
    NOTE = {'summary': 'Orders live in **shop/orders.py**', 'files': [], 'open': [],
            'learned': [{'path': 'shop/orders.py', 'blob': 'b1', 'about': 'Creates orders'}]}

    def setUp(self):
        super().setUp()
        Runner.objects.update(version='0.5.0', last_seen=timezone.now(), providers=[
            {'name': 'claude', 'version': '2', 'models': ['opus', 'sonnet', 'haiku'], 'sign_in': False}])
        self.client.force_login(self.staff)
        self.page = reverse('runners:project', args=[self.project.pk])
        self.post('set-up', self.project.pk, account=self.account.pk)

    def post(self, view, /, *args, **data):
        return self.client.post(reverse('runners:' + view, args=args), data, follow=True)

    def talk(self, text='Can customers cancel an order?'):
        self.post('talk', self.project.pk, prompt=text)
        return Relay.objects.first()

    def work(self, action=None, state='done', tokens=1000, status=200, **values):
        """The runner takes the next job, checks who it is for and reports it."""
        job = self.call('claim').json()['job']
        result = self.NOTE if job['kind'] == 'note' else {**self.BLANK, 'action': action, **values}
        body = {'state': state, 'result': result, 'tokens': {'input': tokens, 'cached': 0, 'output': 0}}
        self.assertEqual(self.call('finish', body, key=job['id']).status_code, status)
        return job

    def assigned(self, **values):
        relay = self.talk(**values)
        self.work('assign', department='Development')
        return relay

    HIRES = [{'who': 'Explorer', 'task': 'Find where orders change'}, {'who': 'Reviewer', 'task': 'Look for bugs there'}]


class OfficeTests(OfficeCase):
    """The owner talks to a project manager, and a department hires what it needs."""

    def test_setting_it_up_creates_two_people_once(self):
        self.post('set-up', self.project.pk, account=self.account.pk)
        self.assertEqual(sorted(Agent.objects.exclude(post='').values_list('name', 'post', 'model', 'effort')), [
            ('Development', 'head', 'sonnet', 'medium'), ('Project manager', 'manager', 'haiku', 'low')])
        page = self.client.get(self.page)
        self.assertContains(page, 'What do you need?')
        # They are not offered as agents to call directly.
        self.assertEqual([agent.name for agent in page.context['agents']], ['Ana'])
        self.assertContains(self.post('set-up', self.project.pk, account='x'), 'Choose an account')

    def test_from_the_request_to_the_answer(self):
        self.assertFalse(Project.objects.get().ask_first)
        self.post('limits', self.project.pk, budget='100000', ask_first='on')
        relay = self.talk()
        manager = self.work('assign', department='Development')
        self.assertEqual((manager['kind'], manager['model'], manager['prompt']), ('manage', 'haiku', 'Can customers cancel an order?'))
        self.assertEqual([row['name'] for row in manager['office']['departments']], ['Development'])
        self.assertEqual((manager['office']['people'], manager['office']['hires']), ([], 0))
        head = self.work('hire', answer='It is about orders', hires=self.HIRES)
        self.assertEqual((head['kind'], head['office']['hires'], head['office']['department']), ('lead', 3, 'Development'))
        # Nobody starts until the owner says so, and the dashboard asks for it.
        self.assertIsNone(self.call('claim').json()['job'])
        self.assertContains(self.client.get('/'), 'Development on app wants to hire Explorer and Reviewer')
        for address in (self.page, '/tasks/', reverse('runners:relay', args=[relay.pk])):
            self.assertContains(self.client.get(address), 'Find where orders change', msg_prefix=address)
        self.post('relay-continue', relay.pk)
        first, second = self.work(), self.work()
        self.assertEqual((first['kind'], first['model'], first['task']), ('note', 'haiku', 'Find where orders change'))
        self.assertIn('It is about orders', first['notes'])
        self.assertEqual((second['effort'], second['task']), ('high', 'Look for bugs there'))
        self.assertIn('Orders live in', second['notes'])
        last = self.work('answer', answer='| Step | File |\n|---|---|\n| 1 | `a.py` |', decisions=['Orders keep their history'])
        self.assertEqual((last['kind'], last['office']['hires']), ('lead', 1))
        self.assertIn('2. Development, before this', last['notes'])
        relay = Relay.objects.get()
        self.assertEqual((relay.state, relay.used, relay.jobs.count()), ('done', (5000, 0), 5))
        page = self.client.get(reverse('runners:relay', args=[relay.pk]))
        self.assertContains(page, '<td><code>a.py</code></td>')
        self.assertContains(page, 'passed it to Development')
        self.assertContains(self.client.get('/tasks/'), 'All 1<')
        self.assertContains(self.client.get('/conversations/'), 'Development')
        self.assertContains(self.client.get('/activity/'), 'passed it to Development')
        # Only the owner decides. What a department calls a decision stays in its answer.
        self.assertFalse(Entry.objects.exists())

    def test_a_department_cannot_decide_for_the_owner(self):
        relay = self.assigned()
        old = Entry.objects.create(project=self.project, relay=relay, kind='decision', author='Development', text='Prices never change')
        self.work('answer', answer='x')
        self.post('decide', project=self.project.pk, text='Prices have taxes')
        for address in (self.page + '?tab=knowledge', reverse('runners:decisions')):
            page = self.client.get(address)
            self.assertContains(page, 'Prices have taxes', msg_prefix=address)
            self.assertNotContains(page, 'Prices never change', msg_prefix=address)
        self.assertEqual(self.post('forget', old.pk).status_code, 404)
        self.talk('Plan it')
        self.assertEqual(self.call('claim').json()['job']['decided'], '- Prices have taxes')

    def test_the_manager_cannot_answer_when_nothing_is_known(self):
        self.talk()
        job = self.work('answer', answer='Development has to look at it.', status=400)
        self.assertFalse(job['office']['informed'])
        self.assertEqual(Job.objects.get().state, 'running')
        Job.objects.update(state='queued')
        Goal.objects.create(project=self.project, title='Sell more')
        self.assertTrue(self.work('answer', answer='One goal is open.')['office']['informed'])

    def test_the_manager_answers_what_is_known(self):
        self.project.file_notes.create(path='a.py', blob='b', about='Orders')
        self.talk()
        self.work('answer', answer='No, not yet.')
        self.assertEqual((Relay.objects.get().state, Job.objects.count()), ('done', 1))
        self.talk('And why not?')
        self.assertIn('No, not yet.', self.work('answer', answer='x')['recent'])

    def test_a_question_waits_and_its_answer_is_remembered(self):
        relay = self.assigned()
        self.work('ask', question='After paying too?', options=['Yes', 'No', ' '], suggestion='No, it is simpler')
        self.assertIsNone(self.call('claim').json()['job'])
        self.assertContains(self.client.get('/'), 'Development asks you about app')
        self.assertContains(self.client.get(self.page), 'No, it is simpler')
        self.assertContains(self.post('relay-continue', relay.pk), 'Answer the question first')
        question = Entry.objects.get()
        self.assertEqual(question.options, ['Yes', 'No'])
        self.assertContains(self.post('answer', question.pk), 'write your answer')
        self.post('answer', question.pk, option='No')
        self.assertContains(self.post('answer', question.pk, option='Yes'), 'already answered')
        again = self.work('answer', answer='Done')
        self.assertIn('You asked: After paying too? The answer: No', again['comments'])
        self.assertEqual((again['kind'], again['office']['questions'], again['decided']), ('lead', 2, ''))
        # Later requests know it, until the owner takes it out of the notebook.
        self.talk('Another one')
        self.assertEqual(self.work('answer', answer='x')['decided'], '- After paying too? -> No')
        self.post('forget', question.pk)
        self.talk('One more')
        self.assertEqual(self.work('answer', answer='x')['decided'], '')

    def test_another_plan_on_request(self):
        Project.objects.update(ask_first=True)
        relay = self.assigned()
        self.work('hire', hires=self.HIRES)
        self.post('reply', relay.pk, text='Without the reviewer')
        again = self.work('hire', hires=self.HIRES[:1])
        self.assertIn('Without the reviewer', again['comments'])
        self.assertEqual(again['office']['hires'], 3)
        self.assertEqual([step['agent'] for step in Relay.objects.get().plan], ['Explorer'])
        self.post('relay-end', relay.pk)
        self.assertEqual(Relay.objects.get().state, 'stopped')

    def test_comments_are_read_between_steps(self):
        relay = self.assigned()
        self.post('reply', relay.pk, text='Look at refunds too')
        self.assertContains(self.client.get(reverse('runners:relay', args=[relay.pk])), 'Not read yet')
        job = self.call('claim').json()['job']
        self.assertIn('Look at refunds too', job['comments'])
        # One that arrives while the answer is being written gets another round.
        self.post('reply', relay.pk, text='And in Spanish')
        self.call('finish', {'state': 'done', 'tokens': {'input': 1, 'cached': 0, 'output': 1},
                             'result': {**self.BLANK, 'action': 'answer', 'answer': 'First version'}}, key=job['id'])
        again = self.work('answer', answer='Final')
        self.assertIn('And in Spanish', again['comments'])
        self.assertIn('First version', again['notes'])
        self.assertEqual(Relay.objects.get().state, 'done')
        self.assertContains(self.post('reply', relay.pk, text='Late'), 'too old to go on')

    def test_only_what_was_offered_is_accepted(self):
        Project.objects.update(ask_first=False)
        self.talk()

        def refused(*args, **values):
            job = self.work(*args, status=400, **values)
            # What the program does next: the same report, as failed and with its tokens.
            self.call('finish', {'state': 'failed', 'error': 'output', 'tokens': {'input': 1000, 'cached': 0, 'output': 0}}, key=job['id'])
            relay = Relay.objects.get()
            self.assertEqual((relay.last.state, relay.state), ('failed', 'stopped'))
            self.post('relay-continue', relay.pk)
        refused('assign', department='Marketing')
        refused('hire', hires=self.HIRES)
        self.work('assign', department='Development')
        refused('hire', hires=[{'who': 'Hacker', 'task': 'x'}])
        self.work('hire', hires=self.HIRES * 3)  # Three at most, and no permission needed here.
        for _ in range(3):
            self.assertEqual(self.work()['kind'], 'note')
        self.assertEqual(self.work('hire', hires=self.HIRES, status=400)['office']['hires'], 0)

    def test_the_maximum_and_the_limits_form(self):
        self.assertContains(self.post('limits', self.project.pk, budget='7'), 'one of the maximums')
        self.post('limits', self.project.pk, budget='50000')
        relay = self.talk()
        self.assertEqual((relay.max_tokens, relay.review), (50_000, False))
        self.work('assign', department='Development', tokens=60_000)
        self.assertEqual(Relay.objects.get().hold, 'budget')
        self.post('relay-continue', relay.pk)
        self.assertEqual(self.call('claim').json()['job']['kind'], 'lead')

    def test_work_is_done_in_the_order_it_was_asked(self):
        self.assigned()
        self.work('ask', question='Which one?')
        other = self.talk('Another thing')
        self.assertEqual(Relay.objects.count(), 2)
        self.talk('Another thing')  # Two taps are one request.
        self.assertEqual(Relay.objects.count(), 2)
        self.post('answer', Entry.objects.get().pk, answer='The first')
        self.assertEqual(self.work('assign', department='Development')['prompt'], other.prompt)
        self.assertIn('The first', self.work('answer', answer='Done')['comments'])

    def test_files_are_read_once_while_they_do_not_change(self):
        Project.objects.update(ask_first=False)
        self.assigned()
        self.work('hire', hires=self.HIRES[:1])
        self.work()
        known = self.work('answer', answer='x')['known']
        self.assertEqual(known, [{'path': 'shop/orders.py', 'blob': 'b1', 'about': 'Creates orders'}])
        self.assertContains(self.client.get(self.page + '?tab=knowledge'), '1 file known')
        self.job(kind='card')
        job = self.call('claim').json()['job']
        self.assertNotIn('known', job)  # A summary is written from the code.
        rows = [{'path': 'b.py', 'blob': 'b2', 'about': 'x' * 900}, {'path': 'b.py'}, 7, {'path': 'c\x00', 'blob': 'b', 'about': 'x'}, {'path': 'p' * 401, 'blob': 'b', 'about': 'x'}]
        self.call('finish', {'state': 'done', 'result': {**CARD, 'learned': rows}, 'stale': ['shop/orders.py', 3]}, key=job['id'])
        self.assertEqual([(row.path, len(row.about)) for row in self.project.file_notes.all()], [('b.py', 240)])

    def test_the_notes_that_suit_the_request_go_first(self):
        for path, about in (('shop/cart.py', 'Adds up the basket'), ('shop/refunds.py', 'Gives money back'), *((f'other/{number}.py', 'x' * 200) for number in range(60))):
            self.project.file_notes.create(path=path, blob='b', about=about)
        self.talk('Can REFUNDS reach the basket?')
        known = self.work('answer', answer='x')['known']
        self.assertEqual({row['path'] for row in known[:2]}, {'shop/cart.py', 'shop/refunds.py'})
        self.assertLess(sum(len(row['path'] + row['about']) for row in known), 5001)

    def test_an_old_program_is_not_used(self):
        Runner.objects.update(version='0.4.0')
        self.assertContains(self.post('talk', self.project.pk, prompt='x'), 'too old')
        self.assertContains(self.client.get(self.page), 'is out of date')
        self.assertFalse(Job.objects.exists())

    def test_the_manager_can_write_the_summary(self):
        self.post('request', self.project.pk, kind='card')
        self.assertEqual(Job.objects.get().agent, 'Project manager')

    def test_an_older_summary_does_not_replace_a_newer_one(self):
        old, new = (self.job(kind='card', state='done', result={**CARD, 'summary': text}) for text in ('Old', 'New'))
        self.post('review', new.pk, decision='accept')
        self.assertContains(self.post('review', old.pk, decision='accept'), 'newer summary')
        self.assertEqual(Project.objects.get().card['summary'], 'New')
        old.refresh_from_db()
        self.assertFalse(old.to_review)

    def test_positions_in_the_agent_form(self):
        data = {'name': 'Design', 'account': self.account.pk, 'project': self.project.pk, 'post': 'head'}
        self.assertContains(self.post('agent-new', **data), 'Say what it takes care of')
        self.post('agent-new', **data, purpose='How the screens look')
        self.talk()
        self.assertEqual([row['name'] for row in self.work('assign', department='Design')['office']['departments']], ['Design', 'Development'])
        self.assertEqual(self.work('answer', answer='x')['office']['department'], 'Design')
        self.assertContains(self.post('agent-new', **{**data, 'name': 'Two', 'post': 'manager'}), 'already has a project manager')
        self.assertContains(self.post('agent-new', **{**data, 'name': 'Three', 'project': ''}), 'belongs to one project')

    def test_only_staff_and_only_with_the_button(self):
        relay = self.assigned()
        self.work('ask', question='Which?')
        entry = Entry.objects.get()
        for name, key in (('set-up', self.project.pk), ('talk', self.project.pk), ('limits', self.project.pk), ('answer', entry.pk),
                          ('reply', relay.pk), ('forget', entry.pk)):
            address = reverse('runners:' + name, args=[key])
            self.assertEqual(Client().post(address).status_code, 302, name)
            self.assertEqual(self.client.get(address).status_code, 405, name)


class ThreadTests(OfficeCase):
    """A request is a conversation: the owner writes at any time, and one agent goes on from there."""

    def setUp(self):
        super().setUp()
        Runner.objects.update(version='0.16.0')

    def answered(self, text='No, not yet.'):
        relay = self.assigned()
        self.work('answer', answer=text)
        return relay

    def say(self, text, to='', **more):
        return self.post('reply', Relay.objects.last().pk, text=text, to=to, **more)

    def direct(self, answer='Yes'):
        job = self.call('claim').json()['job']
        self.assertEqual(self.call('finish', {'state': 'done', 'result': {'answer': answer}, 'tokens': {'input': 10, 'cached': 0, 'output': 0}}, key=job['id']).status_code, 200)
        return job

    def shot(self, size=(3000, 1500), kind='PNG', name='error.png'):
        out = io.BytesIO()
        picture, exif = Image.new('RGB', size, 'navy'), Image.Exif()
        exif[0x010F] = 'A private camera'
        picture.save(out, kind, exif=exif)
        return SimpleUploadedFile(name, out.getvalue(), 'image/png')

    def test_it_goes_on_after_the_answer(self):
        relay = self.answered()
        self.assertContains(self.say('Then plan how to do it'), 'Then plan how to do it')
        relay.refresh_from_db()
        self.assertEqual((relay.round, relay.state, relay.used, relay.number), (2, 'running', (0, 0), 1))
        manager = self.work('assign', department='Development')
        self.assertEqual((manager['kind'], manager['prompt'], manager['comments'], manager['notes']), ('manage', 'Then plan how to do it', '', ''))
        self.assertEqual(manager['thread'], 'The person responsible: Can customers cancel an order?\n\nDevelopment: No, not yet.')
        self.assertTrue(manager['office']['informed'])
        self.assertEqual(self.work('answer', answer='In two steps.')['prompt'], 'Then plan how to do it')
        # One thread everywhere, with the name it was born with.
        page = self.client.get(reverse('runners:relay', args=[relay.pk]))
        text = page.content.decode()
        self.assertLess(text.index('No, not yet.'), text.index('Then plan how to do it'))
        self.assertLess(text.index('Then plan how to do it'), text.index('In two steps.'))
        self.assertContains(page, '<h1>Can customers cancel an order?</h1>')
        self.assertContains(self.client.get('/tasks/'), 'All 1<')
        inbox = self.client.get('/conversations/')
        self.assertEqual([item.pk for item in inbox.context['page']], [relay.pk])
        self.assertContains(inbox, 'In two steps.')
        self.assertContains(self.client.get('/conversations/?q=two+steps'), 'Can customers cancel')
        self.assertContains(self.client.get('/conversations/?q=nowhere'), 'Nothing matches')

    def test_the_owner_chooses_who_answers(self):
        self.answered()
        self.say('@development and refunds?')
        self.assertEqual(self.work('answer', answer='No')['kind'], 'lead')
        self.say('Is it safe?', to='Reviewer')
        job = self.direct('It is')
        self.assertEqual((job['kind'], job['model'], job['effort'], job['prompt']), ('ask', 'sonnet', 'high', 'Is it safe?'))
        self.assertIn('Development: No', job['thread'])
        self.say('Mail me at me@Reviewer.test, @Nobody', to='Stranger')  # Names nobody, so the manager reads it.
        self.assertEqual(self.work('answer', answer='x')['kind'], 'manage')
        page = self.client.get(reverse('runners:relay', args=[Relay.objects.get().pk]))
        self.assertContains(page, 'Reviewer</strong>')
        self.assertEqual(page.context['usual'], 'Project manager')
        self.assertIn('Ana', page.context['people'])

    def test_a_new_request_can_name_somebody_too(self):
        self.talk('@Development look at the cart')
        self.assertEqual(self.work('answer', answer='x')['kind'], 'lead')

    def test_a_note_wakes_nobody(self):
        self.answered()
        self.say('I will ask the clinic', to='-')
        self.assertIsNone(self.call('claim').json()['job'])
        self.assertEqual(Relay.objects.get().state, 'done')
        self.say('They said yes')
        self.assertIn('I will ask the clinic', self.work('answer', answer='x')['thread'])

    def test_it_goes_on_after_a_stop_a_failure_or_an_end(self):
        relay = self.assigned()
        job = self.call('claim').json()['job']
        self.call('finish', {'state': 'failed', 'error': 'timeout'}, key=job['id'])
        self.say('Only the cart, then')
        self.assertEqual(self.work('ask', question='Which one?')['prompt'], 'Only the cart, then')
        self.say('The small one')  # Writing answers the question that is waiting.
        self.assertEqual(Entry.objects.get(kind='question').answer, 'The small one')
        self.client.post(reverse('runners:cancel', args=[Relay.objects.get().last.pk]))
        self.say('Forget that. What is missing?')
        self.assertEqual(self.work('answer', answer='x')['office']['questions'], 3)
        self.assertEqual(Relay.objects.get(pk=relay.pk).state, 'done')

    def test_writing_gives_the_same_maximum_again(self):
        self.post('limits', self.project.pk, budget='50000')
        self.talk()
        self.work('assign', department='Development', tokens=60_000)
        self.assertEqual(Relay.objects.get().hold, 'budget')
        self.say('Be brief')
        self.assertEqual(Relay.objects.get().max_tokens, 110_000)
        self.assertIn('Be brief', self.work('answer', answer='x', tokens=60_000)['comments'])
        self.say('And the rest?')
        self.assertEqual((Relay.objects.get().max_tokens, Relay.objects.get().used), (50_000, (0, 0)))

    def test_while_they_work_the_one_named_reads_it_next(self):
        self.assigned()
        job = self.call('claim').json()['job']
        self.say('@Reviewer look at it afterwards')
        self.call('finish', {'state': 'done', 'result': {**self.BLANK, 'action': 'answer', 'answer': 'Here it is'}, 'tokens': {'input': 1, 'cached': 0, 'output': 1}}, key=job['id'])
        job = self.direct()
        self.assertEqual(job['kind'], 'ask')
        self.assertIn('look at it afterwards', job['comments'])
        self.assertIn('Here it is', job['notes'])

    def test_agents_in_turns_become_a_conversation(self):
        second = Agent.objects.create(name='Eva', account=self.account, project=self.project)
        self.post('request', self.project.pk, kind='relay', prompt='How do orders work?', max_tokens='100000', step1=self.agent.pk, step2=second.pk)
        self.work()
        self.direct('With a cart')
        self.say('And without an account?', to='Eva')
        job = self.direct()
        self.assertEqual((job['kind'], job['turn']), ('ask', {}))
        self.assertIn('Eva: With a cart', job['thread'])

    def test_without_a_manager_the_same_agent_goes_on(self):
        Agent.objects.exclude(post='').delete()
        self.post('request', self.project.pk, kind='ask', prompt='What is it?', agent=self.agent.pk)
        self.assertEqual(self.direct('A shop')['instructions'], 'Eres Ana')
        self.say('For whom?')
        self.assertEqual(self.direct()['instructions'], 'Eres Ana')
        self.assertContains(self.client.get(reverse('runners:relay', args=[Relay.objects.get().pk])), 'Ana answers')

    def test_agents_never_get_the_whole_thread(self):
        relay = self.answered('First. ' + 'x' * 5000)
        for number in range(40):
            Entry.objects.create(project=self.project, relay=relay, kind='comment', author='owner', text=f'Note {number} ' + 'y' * 900, read=timezone.now())
        self.say('Go on')
        thread = self.call('claim').json()['job']['thread']
        self.assertLess(len(thread), 8000)
        self.assertTrue(thread.startswith('The person responsible: Can customers cancel an order?'))
        self.assertIn('Older messages are left out', thread)
        self.assertIn('Note 39', thread)
        self.assertNotIn('Note 20 ', thread)
        address = reverse('runners:relay', args=[relay.pk])
        page = self.client.get(address)
        self.assertEqual((len(page.context['rows']), page.context['earlier']), (30, 15))
        self.assertEqual(self.client.get(address + '?more=2').context['earlier'], 0)

    def test_pictures_reach_the_agent_clean_and_small(self):
        self.post('talk', self.project.pk, prompt='Look at this error', pictures=[self.shot(), self.shot((40, 30), 'JPEG', 'x.jpg')])
        relay = Relay.objects.get()
        rows = list(relay.pictures.all())
        self.assertEqual([(row.width, row.height) for row in rows], [(1568, 784), (40, 30)])
        self.assertNotIn(b'private camera', bytes(rows[1].data))
        job = self.call('claim').json()['job']
        self.assertEqual(job['pictures'], [{'id': row.pk, 'new': True} for row in rows])
        data = self.call('picture', key=job['id'], pk=rows[0].pk).json()['data']
        self.assertEqual(Image.open(io.BytesIO(b64decode(data))).size, (1568, 784))
        other = Relay.objects.create(project=self.project, prompt='x', steps=[], max_tokens=1)
        stray = other.pictures.create(data=b'x', width=1, height=1)
        self.assertEqual(self.call('picture', key=job['id'], pk=stray.pk).status_code, 400)
        self.assertEqual(self.call('picture', key=job['id'], pk=rows[0].pk, token='bad').status_code, 401)
        other.delete()
        self.call('finish', {'state': 'done', 'result': {**self.BLANK, 'action': 'assign', 'department': 'Development'}}, key=job['id'])
        self.assertEqual(self.call('picture', key=job['id'], pk=rows[0].pk).status_code, 400)  # Only while it works.
        self.post('relay-continue', relay.pk)
        self.work('answer', answer='Seen')
        self.say('', pictures=[self.shot((50, 50))])
        self.assertEqual([row['new'] for row in self.call('claim').json()['job']['pictures']], [False, False, True])
        address = reverse('runners:picture', args=[rows[0].pk])
        self.assertContains(self.client.get(reverse('runners:relay', args=[relay.pk])), address)
        found = self.client.get(address)
        self.assertEqual((found['Content-Type'], found['X-Content-Type-Options']), ('image/jpeg', 'nosniff'))
        self.assertEqual(Client().get(address).status_code, 302)

    def test_what_is_not_a_picture_is_refused(self):
        for files, words in (([SimpleUploadedFile('x.png', b'<svg onload=alert(1)>')], 'not a picture'), ([self.shot((9, 9)) for _ in range(5)], '4 pictures at most')):
            self.assertContains(self.post('talk', self.project.pk, prompt='Look', pictures=files), words)
        self.assertFalse(Relay.objects.exists())
        relay = self.answered()
        self.assertContains(self.say('See', pictures=[SimpleUploadedFile('x.png', b'no')]), 'not a picture')
        self.assertContains(self.say(' '), 'Write something first')
        Runner.objects.update(version='0.15.0')
        self.assertContains(self.say('See', pictures=[self.shot((9, 9))]), 'too old')
        self.assertContains(self.say('See'), 'too old')
        self.assertFalse(relay.entries.exists())  # Nothing is kept halfway.

    def test_old_requests_become_threads(self):
        self.answered()
        job = self.job(kind='ask', relay=None, prompt='Alone', agent='Ana', state='done', result={'answer': 'Yes'}, finished=timezone.now())
        Relay.objects.update(number=0)
        import_module('runners.migrations.0023_fill_threads').fill(apps, None)
        job.refresh_from_db()
        self.assertEqual((job.relay.title, job.step, job.relay.state, sorted(Relay.objects.values_list('number', flat=True))), ('Alone', 1, 'done', [1, 2]))
        self.assertEqual(job.relay.moved, job.finished)
        self.assertContains(self.client.get(reverse('runners:relay', args=[job.relay_id])), 'Yes')


class Changing(OfficeCase):
    """A project that an agent may change, and the change it brings."""

    def setUp(self):
        super().setUp()
        Runner.objects.update(version='0.17.0')
        Project.objects.update(changeable=True, branch='main', test_command='make test')
        self.head = Agent.objects.get(post='head')
        Agent.objects.filter(pk=self.head.pk).update(level='works')

    def unlock(self, seconds=60):
        session = self.client.session
        session['settings_unlocked_until'] = time.time() + seconds
        session.save()

    def change(self, commit='b', ok=True, before=False, branch='agents/1', **values):
        return {'branch': branch, 'commit': commit * 40, 'base': 'a' * 40, 'title': 'Let customers cancel', 'left': 0, 'more': 0,
                'test': {'command': 'make test', 'ok': ok, 'before': before, 'seconds': 3, 'tail': 'Ran <b>4</b> tests'},
                'files': [{'path': 'shop/<i>views</i>.py', 'state': 'changed', 'added': 2, 'removed': 1, 'binary': False, 'patch': '@@ -1 +1,2 @@\n-<script>1\n+2\n+3\n'}], **values}

    def deliver(self, change=None, state='done', status=200, answer='Done', **values):
        """The department takes its turn and brings a change."""
        job = self.call('claim').json()['job']
        body = {'state': state, 'result': {**self.BLANK, 'action': 'answer', 'answer': answer, **values} if state == 'done' else None, 'change': change,
                'error': 'limit' if state == 'failed' else '', 'tokens': {'input': 1000, 'cached': 0, 'output': 0}}
        self.assertEqual(self.call('finish', body, key=job['id']).status_code, status)
        return job

    def ready(self, **values):
        relay = self.assigned()
        self.deliver(self.change(**values))
        return relay

    def shown(self, relay):
        return self.client.get(reverse('runners:relay', args=[relay.pk]))

    def accept(self, commit='b'):
        return self.post('work-accept', Work.objects.first().pk, commit=commit * 40)


@isolated_views
class KeyTests(Changing):
    """Variables with a test value, and real keys that only pass through here closed."""
    CLOSED = ','.join(['QUJD' * 171] * 2)
    SIGNED = f'1798800000.{"ab" * 16}.{"A" * 43}='

    def setUp(self):
        super().setUp()
        Runner.objects.update(version='0.20.0', seal='TUlJQ.c2FsdA==.cHJvb2Y=', last_seen=timezone.now())
        self.unlock()
        self.link = reverse('runners:keys', args=[self.project.pk])

    def save(self, name='SHOP_KEY', test='fake-1', sealed='', **more):
        return self.post('key-save', self.project.pk, **{'name': name, 'test': test, 'sealed': sealed, 'proof': self.SIGNED if sealed else '', **more})

    def ask(self, change='', **more):
        return self.post('key-check', self.project.pk, **{'change': change, 'order': keys.order(Project.objects.get()), 'proof': self.SIGNED, **more})

    def orders(self):
        reply = self.call('claim').json()
        return reply['key'], reply['check']

    def kept(self, held=None, **more):
        order = self.orders()[0]
        self.assertEqual(self.call('keys', {'id': order['id'], 'mark': order['mark'], **({'held': held} if held is not None else {}), **more}).status_code, 200)
        return order

    def held(self, **names):
        Project.objects.update(held=names or {'SHOP_KEY': ['api.example.com']}, check_command='make pay')

    def look(self, **query):
        return self.client.get(self.link, query)

    def test_a_real_key_passes_through_closed_and_is_forgotten(self):
        page = self.save(sealed=self.CLOSED)
        self.assertContains(page, 'The real key is on its way to casa')
        self.assertNotContains(page, 'QUJDQUJD')
        self.assertNotIn('QUJD', Change.objects.first().text)
        order = self.kept({'SHOP_KEY': ['api.example.com']})
        self.assertEqual((order['project'], order['name'], order['sealed'], order['proof']), ('code/app', 'SHOP_KEY', self.CLOSED.split(','), self.SIGNED))
        item = Variable.objects.get()
        self.assertEqual((item.sealed, item.test, self.orders()[0]), (None, 'fake-1', None))
        self.assertContains(self.look(), 'Real key on casa, for api.example.com')
        # A new test value leaves the real one alone, and an old answer changes nothing.
        self.save(test='fake-2')
        self.save(sealed=self.CLOSED)
        self.call('keys', {'id': order['id'], 'mark': order['mark'], 'held': {}})
        self.assertIsNotNone(Variable.objects.get().sealed)
        self.kept(error='That key could not be opened here.')
        self.assertContains(self.look(), 'That key could not be opened here.')
        self.assertIsNone(Variable.objects.get().sealed)

    def test_removing_waits_for_the_server(self):
        self.save('MODE', 'dev')
        self.assertNotContains(self.post('key-remove', self.project.pk, name='MODE'), '<strong class="rn-name">MODE')
        self.save('SOON_KEY', sealed=self.CLOSED)  # The server may have it by now.
        self.assertContains(self.post('key-remove', self.project.pk, name='SOON_KEY'), 'casa has to forget it')
        self.assertTrue(self.kept({})['forget'])
        self.held(SHOP_KEY=[], OLD_KEY=[])
        for name in ('SHOP_KEY', 'OLD_KEY'):  # The second one is only on the server.
            self.assertContains(self.post('key-remove', self.project.pk, name=name), 'casa has to forget it')
            order = self.kept({'OLD_KEY': []} if name == 'SHOP_KEY' else {})
            self.assertEqual((order['name'], order['forget'], 'sealed' in order), (name, True, False))
        self.assertFalse(Variable.objects.exists() or keys.listed(Project.objects.get()))
        self.assertContains(self.post('key-remove', self.project.pk, name='NO_KEY'), 'already removed')

    def test_what_is_refused(self):
        live = 'sk_' + 'live_' + 'a1' * 12
        for values, words in (({'name': 'lower'}, 'Write a name such as'), ({'name': 'PATH'}, 'Write a name such as'), ({'name': 'HTTPS_PROXY'}, 'Write a name such as'), ({'test': live}, 'looks like a real key'),
                              ({'test': ''}, 'Write a test value'), ({'test': 'x' * 501}, 'one line of 500'), ({'sealed': live}, 'did not arrive closed'), ({'sealed': ','.join(['QUJD' * 171] * 17)}, 'did not arrive closed'), ({'sealed': self.CLOSED, 'proof': 'x'}, 'did not arrive closed'), ({'name': 'NODE_OPTIONS'}, 'Write a name such as')):
            page = self.save(**values)
            self.assertContains(page, words)
            self.assertNotContains(page, live)
        self.assertFalse(Variable.objects.exists())
        for number in range(30):
            Variable.objects.create(project=self.project, name=f'KEY_{number}', test='x', moved=timezone.now())
        self.assertContains(self.save(), 'A project can have 30 at most')
        for held in ({'x': []}, {'KEY': 'a.com'}, {'KEY': ['<b>.com']}, ['KEY'], {'KEY': ['a.com'] * 6}):
            self.assertEqual(self.call('keys', {'id': 1, 'mark': 'x', 'held': held}).status_code, 400, held)

    def test_it_needs_the_phone_code_and_a_server_that_can(self):
        self.held()
        self.unlock(-1)
        for view, values in (('key-save', {'name': 'A_KEY', 'test': 'x'}), ('key-remove', {'name': 'SHOP_KEY'}), ('key-command', {'command': 'x'}), ('key-check', {})):
            self.assertContains(self.post(view, self.project.pk, **values), 'Type the code from your phone first')
            self.assertEqual(self.client.get(reverse('runners:' + view, args=[self.project.pk])).status_code, 405)
        page = self.look()
        self.assertContains(page, f'value="keys-{self.project.pk}"')
        for words in ('id="key-real"', '>Check it<', '>Remove<'):
            self.assertNotContains(page, words)
        self.assertEqual((Variable.objects.count(), Trial.objects.count(), Project.objects.get().check_command), (0, 0, 'make pay'))
        self.assertEqual(Client().get(self.link).status_code, 302)
        self.unlock()
        for change, words in (({'version': '0.19.0'}, 'cannot give variables to a project yet'), ({'version': '0.16.0'}, 'Only projects in the projects folder')):
            Runner.objects.update(**change)
            self.assertContains(self.look(), words)
            self.assertContains(self.save(), 'cannot give variables to this project')

    def test_without_the_password_there_are_only_test_values(self):
        self.held()
        Runner.objects.update(seal='')
        page = self.look()
        self.assertContains(page, '<code>dch-runner keys</code>')
        for words in ('id="key-real"', 'type="password"', '>Check it<'):
            self.assertNotContains(page, words)
        self.assertContains(self.save('OTHER_KEY', sealed=self.CLOSED), 'has no keys password yet')
        self.assertContains(self.ask(), 'has no keys password yet')
        self.assertContains(self.save('MODE', 'dev'), 'Agents use <code>dev</code>')
        self.assertEqual((Variable.objects.count(), Trial.objects.count()), (1, 0))

    def test_agents_receive_test_values_and_names(self):
        self.save('SHOP_KEY', 'fake-1')
        self.save('MODE', 'dev', sealed=self.CLOSED)
        self.held(SHOP_KEY=['api.example.com'], ONLY_REAL=[])
        Trial.objects.create(project=self.project, commit='a' * 40, command='make pay', state='done', said={'tail': 'only for the owner', 'hosts': [], 'refused': [], 'seconds': 1}, moved=timezone.now())
        self.assigned()
        reply = self.call('claim').json()
        self.assertEqual((reply['job']['work']['given'], reply['job']['work']['real']), ({'MODE': 'dev', 'SHOP_KEY': 'fake-1'}, ['SHOP_KEY', 'ONLY_REAL']))
        self.assertNotIn('only for the owner', json.dumps(reply))
        self.assertNotIn('QUJD', json.dumps(reply['job']))
        self.assertContains(self.client.get(reverse('runners:project', args=[self.project.pk]) + '?tab=team'), 'MODE, ONLY_REAL, SHOP_KEY')

    def test_a_check_of_a_change_that_was_read(self):
        relay = self.ready()
        self.assertNotContains(self.shown(relay), 'with your real keys')
        self.held()
        work = Work.objects.get()
        self.assertContains(self.shown(relay), f'{self.link}?change={work.pk}#check')
        page = self.look(change=work.pk)
        for words in ('<code>make pay</code>', 'It can only connect to api.example.com', f'value="{"b" * 40}" data-branch="agents/1" selected', 'Read “Let customers cancel” first'):
            self.assertContains(page, words)
        self.assertContains(self.ask('c' * 40), 'not the one you were looking at')
        self.assertContains(self.ask('b' * 40, proof=''), 'was not signed in your browser')
        seen = keys.order(Project.objects.get())
        self.assertContains(page, f'name="order" value="{escape(seen)}"')
        Variable.objects.create(project=self.project, name='MODE', test='dev', moved=timezone.now())
        self.assertContains(self.ask('b' * 40, order=seen), 'has changed since you looked')
        self.assertContains(self.ask('b' * 40), 'Waiting for the server')
        self.assertContains(self.ask(), 'running already')
        Variable.objects.update(test='changed later')  # What was signed is what goes.
        order = self.orders()[1]
        self.assertEqual({**order, 'id': 0}, {'id': 0, 'project': 'code/app', 'branch': 'agents/1', 'commit': 'b' * 40, 'command': 'make pay', 'given': {'MODE': 'dev'}, 'proof': self.SIGNED})
        self.assertIsNone(self.orders()[1])
        self.assertContains(self.shown(relay), 'Checking it with your real keys')
        answer = {'id': order['id'], 'ok': False, 'seconds': 4, 'tail': 'paid <b>••••••••</b>', 'hosts': ['api.example.com'], 'refused': ['evil.example.com:443']}
        self.assertEqual(self.call('checks', {**answer, 'tail': 3}).status_code, 400)
        self.call('checks', answer)
        self.call('checks', {**answer, 'ok': True})  # It is said once.
        page = self.look()
        for words in ('It does not work', 'paid &lt;b&gt;••••••••&lt;/b&gt;', 'It also tried to reach evil.example.com:443'):
            self.assertContains(page, words)
        self.assertContains(self.shown(relay), 'It does not work with your real keys.')
        self.assertNotContains(self.shown(relay), 'paid')

    def test_checks_end_and_are_forgotten(self):
        self.assertContains(self.ask(), 'Write the command of the check')
        self.held()
        self.assertContains(self.post('key-command', self.project.pk, command='  make   pay2 '), 'make pay2')
        for number in range(7):
            self.ask()
            order = self.orders()[1]
            self.assertEqual((order['branch'], order['commit'], order['command']), ('', 'a' * 40, 'make pay2'))
            self.call('checks', {'id': order['id'], 'error': 'The project has changed since you looked.'})
        self.assertEqual(Trial.objects.count(), 5)
        self.assertContains(self.look(), 'The project has changed since you looked.')
        self.ask()
        Trial.objects.filter(state='asked').update(moved=timezone.now() - timedelta(minutes=11))
        self.assertIsNone(self.orders()[1])
        self.assertContains(self.look(), 'Nothing was run.')
        self.ask()
        Project.objects.update(changeable=False)
        self.assertIsNone(self.orders()[1])
        self.assertEqual(Trial.objects.first().problem, 'This project cannot be checked from here now.')
        Trial.objects.update(moved=timezone.now() - timedelta(days=8))
        self.look()
        self.assertFalse(Trial.objects.exists())


class WorkTests(Changing):
    """Agents that change a copy of the project: who may, what the owner sees, and how a change reaches the project."""

    def test_from_the_request_to_the_project(self):
        relay = self.talk('Let customers cancel')
        manager = self.work('assign', department='Development')
        self.assertIn('It can change the code.', manager['office']['departments'][0]['purpose'])
        self.assertNotIn('work', manager)
        with patch.object(alerts, '_later') as later:
            Device.objects.create(endpoint='https://fcm.googleapis.com/x', user=self.staff)
            job = self.deliver(self.change())
        self.assertEqual([call.args[1]['body'] for call in later.call_args_list], ['A change is ready for you to accept.'])
        self.assertEqual(job['work'], {'branch': 'agents/1', 'number': 1, 'by': 'Development', 'test': 'make test', 'broken': '', 'given': {}, 'real': []})
        self.assertNotIn('change', job)
        relay.refresh_from_db()
        self.assertEqual((relay.state, relay.hold), ('waiting', 'change'))
        page = self.shown(relay)
        for words in ('Let customers cancel</strong>', '1 file, 2 lines in, 1 out', 'The tests pass', 'Ran &lt;b&gt;4&lt;/b&gt; tests', 'shop/&lt;i&gt;views&lt;/i&gt;.py',
                      '<span class="rn-cut">-&lt;script&gt;1</span>', '>Accept</button>', '>Discard</button>', 'Nothing is sent to GitHub'):
            self.assertContains(page, words)
        # One thing to decide, and only once.
        needs = Needs()
        self.assertEqual((needs.total, needs.spots['work'], needs.spots['threads']), (1, 1, 1))
        self.assertContains(self.client.get('/'), 'Development changed app')
        self.assertContains(self.post('relay-continue', relay.pk), 'Accept the change or discard it first')
        self.assertIsNone(self.call('claim').json()['join'])
        self.assertContains(self.accept(), 'Waiting for the server')
        self.assertContains(self.accept(), 'not the one you were looking at')
        work = Work.objects.get()
        self.assertContains(self.post('reply', relay.pk, text='One more thing'), 'The server is joining the change')
        self.assertEqual(self.call('claim').json()['join'], {'id': work.pk, 'project': 'code/app', 'branch': 'agents/1', 'commit': 'b' * 40, 'title': 'Let customers cancel'})
        self.assertIsNone(self.call('claim').json()['join'])
        for _ in range(2):
            self.assertEqual(self.call('joins', {'id': work.pk, 'done': {'commit': 'd' * 40, 'tested': True}}).status_code, 200)
        work.refresh_from_db()
        relay.refresh_from_db()
        self.assertEqual((work.state, work.made, work.files, work.user, relay.state), ('joined', 'd' * 40, [], 'owner', 'done'))
        self.assertContains(self.shown(relay), 'accepted “Let customers cancel”')
        self.assertFalse(Needs().total)
        self.assertEqual(Change.objects.filter(text__contains='accepted “Let customers cancel”').count(), 1)
        # What follows starts from the project, and knows how it ended.
        self.post('reply', relay.pk, text='And now the emails', to='Development')
        job = self.deliver()
        self.assertNotIn('change', job)
        self.assertIn('accepted the change “Let customers cancel”', job['thread'])

    def test_only_who_was_allowed_can_change_anything(self):
        for name, off, on in ((Agent, {'level': 'reads'}, {'level': 'works'}), (Project, {'changeable': False}, {'changeable': True}), (Runner, {'version': '0.16.0'}, {'version': '0.17.0'})):
            rows = name.objects.filter(pk=self.head.pk) if name is Agent else name.objects.all()
            rows.update(**off)
            self.assigned()
            self.assertNotIn('work', self.deliver(self.change()))
            self.assertFalse(Work.objects.exists())
            rows.update(**on)
        # The manager never, and neither does an agent of every project.
        Agent.objects.filter(post='manager').update(instructions='x')
        for values in ({'post': 'manager', 'project': self.project}, {'project': None, 'post': ''}):
            with self.assertRaises(IntegrityError), transaction.atomic():
                Agent.objects.create(name='Z', account=self.account, level='works', **values)

    def test_what_the_server_says_is_checked(self):
        for wrong in ({'branch': 'main'}, {'branch': 'agents/99'}, {'branch': 'agents/1/../../x'}, {'commit': 'HEAD'}, {'base': '--all'}, {'title': ''}, {'files': 'x'}, {'files': [{'path': 'a', 'state': 'odd'}]}, {'test': []}):
            self.assigned()
            job = self.call('claim').json()['job']
            number = Relay.objects.get(jobs=job['id']).number
            body = {'state': 'done', 'result': {**self.BLANK, 'action': 'answer', 'answer': 'x'}, 'change': {**self.change(branch=f'agents/{number}'), **wrong}}
            self.assertEqual(self.call('finish', body, key=job['id']).status_code, 400, wrong)
            Job.objects.filter(pk=job['id']).update(state='cancelled', finished=timezone.now())
        self.assertFalse(Work.objects.exists())

    def test_it_corrects_its_own_work_a_few_times(self):
        relay = self.ready(ok=False)
        self.assertContains(self.shown(relay), 'is correcting it, because the tests fail')
        self.assertContains(self.shown(relay), 'You can decide when Development ends')
        self.assertContains(self.accept(), 'An agent is still working on it')
        job = self.deliver(self.change('c', ok=False))
        self.assertEqual((job['work']['broken'], job['change']), ('Ran <b>4</b> tests', {'branch': 'agents/1', 'commit': 'b' * 40}))
        self.deliver(self.change('d', ok=False))
        self.assertIsNone(self.call('claim').json()['job'])
        page = self.shown(relay)
        self.assertContains(page, 'Accept it with failing tests?')
        self.assertEqual(Work.objects.get().commit, 'd' * 40)
        self.assertContains(self.accept('b'), 'not the one you were looking at')
        # Writing starts the count again. Tests that failed before are not its fault.
        self.post('reply', relay.pk, text='Try another way', to='Development')
        self.assertEqual(self.deliver(self.change('e', ok=False, before=True))['work']['broken'], '')
        self.assertIsNone(self.call('claim').json()['job'])
        self.assertContains(self.shown(relay), 'they already failed before this change')

    def test_what_is_said_about_a_change_goes_to_who_made_it(self):
        relay = self.ready()
        page = self.shown(relay)
        self.assertEqual(page.context['usual'], 'Development')
        self.assertIn('Project manager', page.context['people'])
        self.post('reply', relay.pk, text='Only for orders not sent yet')
        job = self.deliver(self.change('c'))
        self.assertEqual((job['kind'], job['prompt'], job['change']['commit']), ('lead', 'Only for orders not sent yet', 'b' * 40))
        self.post('reply', relay.pk, text='How is the project?', to='Project manager')
        self.assertEqual(self.work('answer', answer='Fine')['kind'], 'manage')
        self.post('work-drop', Work.objects.get().pk, commit='c' * 40)
        self.assertEqual(self.shown(relay).context['usual'], 'Project manager')

    def test_a_step_is_stopped_halfway_and_goes_on_with_the_same_again(self):
        Project.objects.update(budget=50_000)
        relay = self.assigned()
        job = self.call('claim').json()['job']
        self.assertEqual(job['room'], Relay.objects.get().max_tokens - Relay.objects.get().used[0])
        self.call('finish', {'state': 'failed', 'error': 'budget', 'result': None, 'change': {**self.change(), 'test': None}, 'tokens': {'input': 49_999, 'cached': 0, 'output': 0}}, key=job['id'])
        page = self.shown(relay)
        self.assertContains(page, 'stopped at the most tokens you allow')
        self.assertContains(page, 'What it did until then is kept here.')
        self.assertEqual(Relay.objects.get().room, 12_500)  # Enough to be worth starting.
        self.post('relay-continue', relay.pk)
        again = Relay.objects.get()
        self.assertEqual((again.room, self.call('claim').json()['job']['room']), (50_000, 50_000))

    def test_what_does_not_fit_on_the_page_is_said_before_accepting(self):
        relay = self.assigned()
        change = self.change()
        change['files'] = [{**change['files'][0], 'cut': True, 'runs': 'yes'}, {**change['files'][0], 'path': 'x' * 400, 'patch': '', 'cut': True, 'runs': 'odd'}]
        self.deliver(change)
        page = self.shown(relay)
        for words in ('Part of this change does not fit here', f'git diff {"a" * 10} {"b" * 10}', 'Accept it without reading it whole?', '>Accept anyway</button>', 'not shown whole', 'can be run as a program', 'There is more. Only the start fits here.'):
            self.assertContains(page, words)
        self.assertEqual(Work.objects.get().files[1]['runs'], '')
        self.assertContains(self.accept(), 'Waiting for the server')

    def test_only_the_version_that_was_read_moves(self):
        self.ready()
        read = Work.objects.get()
        Work.objects.update(commit='c' * 40)  # An agent brought another one at that moment.
        self.assertFalse(works.move(read, 'ready', 'agreed'))
        self.assertEqual(Work.objects.get().state, 'ready')

    def test_an_agent_shows_pictures_of_its_change(self):
        relay = self.assigned()
        job = self.call('claim').json()['job']
        Image.new('RGB', (390, 844), '#345').save(out := io.BytesIO(), 'PNG')
        good = b64encode(out.getvalue()).decode()
        for body, status in (({'name': 'cart', 'data': good}, 200), ({'name': 'cart', 'data': good}, 200), ({'name': 'x', 'data': b64encode(b'text').decode()}, 400), ({'name': 'x', 'data': '%'}, 400), ({'name': '', 'data': good}, 400)):
            self.assertEqual(self.call('shown', body, key=job['id']).status_code, status, body['name'])
        for number in range(6):
            self.call('shown', {'name': str(number), 'data': good}, key=job['id'])
        self.assertEqual(Picture.objects.filter(job=job['id']).count(), 4)
        self.call('finish', {'state': 'done', 'result': {**self.BLANK, 'action': 'answer', 'answer': 'Look'}, 'change': self.change(), 'tokens': {'input': 1, 'cached': 0, 'output': 0}}, key=job['id'])
        self.assertContains(self.shown(relay), 'alt="cart, as Development sees it"', 1)
        self.assertEqual(self.call('shown', {'name': 'late', 'data': good}, key=job['id']).status_code, 400)
        self.post('reply', relay.pk, text='Bigger')
        job = self.call('claim').json()['job']  # What it showed does not cost anything again.
        self.assertEqual(job['pictures'], [])
        Job.objects.filter(pk=job['id']).update(works=False)
        self.assertEqual(self.call('shown', {'name': 'x', 'data': good}, key=job['id']).status_code, 400)

    def test_corrections_stop_at_the_maximum(self):
        Project.objects.update(budget=1500)
        relay = self.ready(ok=False)
        relay.refresh_from_db()
        self.assertEqual((relay.hold, relay.unfinished), ('budget', True))
        self.assertContains(self.shown(relay), 'You can decide when the thread ends')
        self.assertContains(self.accept(), 'Answer what it asks first')
        self.post('relay-end', relay.pk)
        relay.refresh_from_db()
        self.assertEqual(relay.hold, 'change')
        self.assertContains(self.accept(), 'Waiting for the server')

    def test_a_reader_looks_at_the_change_and_it_waits_again(self):
        relay = self.ready()
        self.post('reply', relay.pk, text='Is it safe?', to='Reviewer')
        job = self.call('claim').json()['job']
        self.assertEqual((job['change'], 'work' in job), ({'branch': 'agents/1', 'commit': 'b' * 40}, False))
        self.call('finish', {'state': 'done', 'result': {'answer': 'It is'}, 'tokens': {'input': 1, 'cached': 0, 'output': 0}, 'change': self.change('e')}, key=job['id'])
        relay.refresh_from_db()
        self.assertEqual((relay.hold, Work.objects.get().commit), ('change', 'b' * 40))

    def test_what_was_done_before_a_failure_is_kept(self):
        relay = self.assigned()
        self.deliver({**self.change(), 'test': None}, state='failed')
        page = self.shown(relay)
        self.assertContains(page, 'It could not finish. What it did until then is kept here.')
        self.assertNotContains(page, '>Accept</button>')
        self.assertContains(self.accept(), 'It did not finish')
        self.post('relay-continue', relay.pk)
        self.assertEqual(self.deliver()['change']['commit'], 'b' * 40)
        self.assertTrue(Work.objects.get().complete)
        self.assertContains(self.shown(relay), 'No tests were run.')

    def test_discard_and_start_again(self):
        relay = self.ready()
        self.assertContains(self.post('work-drop', Work.objects.get().pk), 'discarded “Let customers cancel”')
        self.assertContains(self.accept(), 'not the one you were looking at')
        self.assertIsNone(self.call('claim').json()['join'])
        self.post('reply', relay.pk, text='Do it simpler', to='Development')
        job = self.deliver(self.change('c', branch='agents/1-2'))
        self.assertNotIn('change', job)
        self.assertIn('discarded the change', job['thread'])
        self.assertEqual(list(Work.objects.values_list('branch', 'state')), [('agents/1-2', 'ready'), ('agents/1', 'dropped')])

    def test_when_it_does_not_fit_or_nobody_answers(self):
        relay = self.ready()
        for answer, state, hold in (({'error': 'There is unsaved work.'}, 'ready', 'change'), (None, 'ready', 'change'), ({'error': 'The project changed on the same lines.', 'again': True}, 'failed', '')):
            self.accept()
            work = self.call('claim').json()['join']
            if answer:
                self.call('joins', {'id': work['id'], **answer})
            else:
                Work.objects.update(moved=timezone.now() - timedelta(minutes=11))
                self.call('sync', {'version': '0.17.0', 'accounts': [], 'projects': []})
                Project.objects.update(available=True, changeable=True, commit='a' * 40)
                Account.objects.update(ready=True)
            relay.refresh_from_db()
            self.assertEqual((Work.objects.get().state, relay.hold), (state, hold))
            self.assertContains(self.shown(relay), answer['error'] if answer else 'did not say how it went')
        # Another server cannot say how it went.
        Runner.objects.create(name='other', token_sha256=digest('u' * 43))
        Work.objects.update(state='joining')
        self.call('joins', {'id': work['id'], 'done': {'commit': 'd' * 40, 'tested': True}}, token='u' * 43)
        self.assertEqual(Work.objects.get().state, 'joining')
        for wrong in ({'id': work['id']}, {'id': work['id'], 'done': {'commit': 'HEAD'}}, {'id': 'x', 'error': 'y'}):
            self.assertEqual(self.call('joins', wrong).status_code, 400)

    def test_the_permission_asks_for_the_phone_code(self):
        Agent.objects.update(level='reads')
        page = reverse('runners:agent', args=[self.head.pk])
        self.assertContains(self.client.get(page), 'Let it work')
        self.assertContains(self.post('agent-level', self.head.pk, level='works'), 'Type the code from your phone first')
        self.unlock()
        self.assertContains(self.post('agent-level', self.head.pk, level='works'), 'Only let it read')
        self.assertContains(self.client.get(self.page_of_team()), 'can change the code')
        self.assertContains(self.client.get(reverse('runners:project', args=[self.project.pk])), 'Works on a copy')
        self.unlock(-1)
        # Another name keeps it. Another project does not, and taking it away never asks.
        form = {'name': 'Builders', 'account': self.account.pk, 'project': self.project.pk, 'post': 'head', 'purpose': 'Builds', 'model': '', 'effort': '', 'instructions': ''}
        self.client.post(page, form)
        self.head.refresh_from_db()
        self.assertEqual((self.head.name, self.head.level), ('Builders', 'works'))
        other = Project.objects.create(runner=self.runner, key='code/other', commit='a' * 40, enabled=True, changeable=True)
        self.client.post(page, {**form, 'project': other.pk})
        self.head.refresh_from_db()
        self.assertEqual((self.head.project, self.head.level), (other, 'reads'))
        for agent in (Agent.objects.get(post='manager'), self.agent):
            self.unlock()
            self.assertContains(self.post('agent-level', agent.pk, level='works'), 'cannot work in that project')
        Agent.objects.filter(pk=self.head.pk).update(level='works')
        self.unlock(-1)
        self.post('agent-level', self.head.pk, level='reads')
        self.head.refresh_from_db()
        self.assertEqual(self.head.level, 'reads')

    def page_of_team(self):
        return reverse('runners:project', args=[self.project.pk]) + '?tab=team'

    def test_how_the_project_is_tested(self):
        for written, kept in (('  python manage.py   test ', 'python manage.py test'), ('', ''), ('x' * 201, '')):
            self.post('limits', self.project.pk, budget='100000', test_command=written)
            self.project.refresh_from_db()
            self.assertEqual(self.project.test_command, kept)
        Project.objects.update(card={**CARD, 'commands': [{'name': 'Tests', 'command': 'npm test'}]})
        self.assertContains(self.client.get(self.page_of_team()), 'placeholder="npm test"')

    def test_files_that_run_by_themselves_are_marked(self):
        for path, marked in (('.claude/settings.json', True), ('app/.github/workflows/x.yml', True), ('docs/CLAUDE.md', True), ('.envrc', True), ('shop/claude.py', False), ('github/workflows.md', False)):
            self.assertEqual(works.delicate(path), marked, path)
        relay = self.ready(files=[{'path': '.vscode/tasks.json', 'state': 'new', 'added': 1, 'removed': 0, 'binary': False, 'patch': '+x'}])
        self.assertContains(self.shown(relay), 'may use .vscode/tasks.json by themselves')


class PriceTests(SimpleTestCase):
    def test_a_strong_model_costs_what_its_price_says(self):
        self.assertEqual(prices.cost('claude-haiku-5-5', 38419, 161939, 4905), 7914)
        self.assertEqual(prices.cost('opus', 38419, 161939, 4905), 284164)
        self.assertEqual(prices.cost('gpt-5.6-terra', 1000, 0, 100), 3200)
        for name in ('claude-opus-5-6-20261104', 'Opus', 'claude-opus-5-6[1m]'):
            self.assertEqual(prices.label(name), 'Opus 5.6')
        self.assertIsNone(prices.cost('something-new', 1, 1, 1))
        self.assertIsNone(prices.cost('opus', None, None, None))
        self.assertEqual((prices.label(''), prices.family('something-new'), prices.family('gpt-6.1-terra')), ('Unknown model', 0, 6))

    def test_every_model_has_a_family_and_a_sensible_price(self):
        for name, (label, read, reused, written) in prices.PRICES.items():
            with self.subTest(name=name):
                self.assertTrue(prices.family(name))
                self.assertLess(reused, read)
                self.assertLess(read, written)
        self.assertLessEqual(set(prices.SHORT.values()), set(prices.PRICES))

    def test_chart_ends_in_a_clean_number(self):
        self.assertEqual([spending.round_up(value) for value in (0, 7, 950, 1001, 7914, 284164)], [2, 8, 1000, 2000, 8000, 400000])


@isolated_views
class SpendingTests(Base):
    """What each step cost, where it went and whether it was worth it."""

    def setUp(self):
        super().setUp()
        Runner.objects.update(last_seen=timezone.now())
        self.client.force_login(self.staff)
        self.page = reverse('runners:spending')

    def finish(self, tokens, **values):
        job = self.job(kind='ask', prompt='How do orders work?', state='running', started=timezone.now(), **values)
        answer = self.call('finish', {'state': 'done', 'result': {'answer': 'So'}, **tokens}, key=job.pk)
        job.refresh_from_db()
        return answer.status_code, job

    def past(self, days=0, cost=1000, model='claude-haiku-5-5', **values):
        when = timezone.now() - timedelta(days=days)
        return self.job(**{'kind': 'ask', 'state': 'done', 'prompt': 'What?', 'agent': 'Ana', 'used_model': model, 'cost': cost, 'tokens_in': 100,
                           'tokens_cached': 0, 'tokens_out': 100, 'result': {'answer': 'So'}, 'started': when - timedelta(seconds=40), 'finished': when, **values})

    def test_each_step_keeps_its_cost(self):
        read = {'input': 1000, 'cached': 0, 'output': 100}
        # The program's own figure wins. Without one, the table answers.
        self.assertEqual(self.finish({'tokens': {**read, 'model': 'claude-haiku-5-5', 'cost': 777}})[1].cost, 777)
        self.assertEqual(self.finish({'tokens': {**read, 'model': 'claude-haiku-5-5', 'cost': 0}})[1].cost, 150)
        self.assertEqual(self.finish({'tokens': read}, model='gpt-5.6-terra')[1].cost, 3200)
        # Nobody said the model, so it is the one of the account.
        job = self.finish({'tokens': read})[1]
        self.assertEqual((job.used_model, job.cost), ('opus', 6000))
        self.assertIsNone(self.finish({'tokens': {**read, 'model': 'something-new'}})[1].cost)
        self.assertIsNone(self.finish({})[1].cost)
        for wrong in (-1, '5', 1.5, True):
            self.assertEqual(self.finish({'tokens': {**read, 'cost': wrong}})[0], 400)
            Job.objects.filter(state='running').delete()

    def test_each_step_keeps_how_far_the_plan_moved(self):
        self.assertEqual(self.finish({'plan': {'session': [3, 9], 'week': [50, 50]}})[1].plan, {'session': [3, 9], 'week': [50, 50]})
        self.assertIsNone(self.finish({'plan': None})[1].plan)
        for wrong in ([], {'month': [1, 2]}, {'week': [5, 4]}, {'week': [1]}, {'week': [1, 101]}, {'week': [True, 2]}, {'week': 'x'}):
            self.assertEqual(self.finish({'plan': wrong})[0], 400)
            Job.objects.filter(state='running').delete()

    def test_the_page_adds_up(self):
        other = Project.objects.create(runner=self.runner, key='code/shop', enabled=True)
        self.past(cost=1000)
        self.past(days=1, cost=250_000, model='claude-opus-5-6', project=other, agent='Development', prompt='The dear one')
        self.past(days=2, cost=4000, state='failed')
        self.past(days=3, cost=None, model='something-new')
        self.past(days=20, cost=9000, model='gpt-5.6-terra')
        self.past(days=80, cost=70_000)
        page = self.client.get(self.page + '?period=7')
        report = page.context['report']
        self.assertEqual((report['total'], report['steps'], report['lost'], report['unknown']), (255_000, 4, 4000, 1))
        self.assertEqual(sum(column['total'] for column in report['chart']['columns']), 255_000)
        # Work without a price is counted apart, so it does not look free.
        self.assertEqual([row['name'] for row in report['by_model']], ['Opus 5.6', 'Haiku 5.5'])
        self.assertEqual((report['requests'], report['average']), (4, 85_000))
        self.assertContains(page, '1 step is not in these amounts')
        self.assertContains(page, 'D$255k')
        self.assertContains(page, 'The dear one')
        self.assertEqual(self.client.get(self.page).context['report']['total'], 264_000)
        months = self.client.get(self.page + '?period=90').context['report']
        self.assertEqual((months['total'], len(months['chart']['columns']) in (13, 14)), (334_000, True))
        self.assertEqual(self.client.get(self.page + f'?period=7&project={other.pk}').context['report']['total'], 250_000)
        for odd in ('?period=x', '?period=7&project=x', '?project=99999'):
            self.assertEqual(self.client.get(self.page + odd).status_code, 200)

    def test_an_empty_office_says_so(self):
        self.assertContains(self.client.get(self.page), 'No agent has worked in this period')
        self.past(cost=None, model='something-new')
        page = self.client.get(self.page)
        self.assertContains(page, '1 step is not in these amounts')
        self.assertNotContains(page, 'id="days"')

    def test_steps_of_one_request_count_once(self):
        relay = Relay.objects.create(project=self.project, prompt='x', requested_by='owner', max_tokens=1000, steps=[])
        self.past(relay=relay, cost=100)
        self.past(relay=relay, cost=9000, model='claude-opus-5-6', kind='lead')
        report = self.client.get(self.page).context['report']
        self.assertEqual((report['requests'], report['steps'], report['average']), (1, 2, 9100))
        self.assertEqual([(row['name'], row['cost']) for row in report['models']], [('Opus 5.6', 9100)])

    def test_a_useful_answer_carries_the_cost_of_the_others(self):
        good, bad, silent = self.past(cost=1000), self.past(cost=5000), self.past(cost=90)
        mark = lambda job, said: self.client.post(reverse('runners:useful', args=[job.pk]), {'useful': said}, follow=True)
        self.assertContains(mark(good, 'yes'), 'aria-pressed="true"', count=1)
        mark(bad, 'no')
        worth = self.client.get(self.page).context['report']['worth']
        self.assertEqual(worth, {'marked': 2, 'useful': 1, 'each': 6000})
        mark(bad, 'no')  # The same again takes the mark away.
        self.assertIsNone(Job.objects.get(pk=bad.pk).accepted)
        self.assertEqual(self.client.get(reverse('runners:useful', args=[silent.pk])).status_code, 405)
        # A summary has its own decision, and unfinished work has no answer.
        for job in (self.past(kind='card'), self.past(state='failed')):
            self.assertEqual(mark(job, 'yes').status_code, 404)

    def plan(self, name='personal'):
        """What Subscriptions says about one account."""
        found = self.client.get(self.page + '?tab=subscriptions').context['subscriptions']
        return next(row for row in found if row['account'].name == name)

    def test_our_own_figure_waits_for_enough_points(self):
        self.past(cost=20_000, account='personal', plan={'week': [10, 14], 'session': [0, 20]})
        session, week = self.plan()['windows']
        self.assertEqual((week['known'], week['points']), (False, 4))
        self.assertEqual((session['known'], session['point'], session['whole'], session['margin']), (True, 1000, 100_000, 22))
        self.assertEqual(session['models'], [])
        self.past(cost=100_000, model='claude-opus-5-6', plan={'session': [20, 45]})
        session = self.plan()['windows'][0]
        self.assertEqual((session['points'], session['point']), (45, 2667))
        self.assertEqual([(row['name'], row['point']) for row in session['models']], [('Opus 5.6', 4000), ('Haiku 5.5', 1000)])
        page = self.client.get(self.page + '?tab=subscriptions')
        self.assertContains(page, '1% of 5 hours buys D$2.7k')
        self.assertContains(page, 'Still measuring: 4 of 10 points')

    def test_each_subscription_says_what_was_taken_out_and_what_it_could_give(self):
        self.client.post(reverse('runners:account', args=[self.account.pk]), {'price': '100'})
        self.past(cost=2_000_000, tokens_in=1000, tokens_cached=5000, tokens_out=200, plan={'week': [10, 20]})
        self.past(cost=1_000_000, tokens_in=500, days=40)  # Out of the last 30 days.
        found = self.plan()
        self.assertEqual((found['tokens'], found['read'], found['reused'], found['written'], found['cost']), (6200, 1000, 5000, 200, 2_000_000))
        # 10% of a week was worth 2 real dollars, so the whole week gives 20 and a month of 30 days gives 85.7.
        self.assertEqual((found['month'], round(found['each'], 3), found['used']), (85_714_286, .857, 2))
        page = self.client.get(self.page + '?tab=subscriptions')
        for words in ('personal</span></th>', '$100', '$2.00', '$85.71', '$0.86', 'Write it'):
            self.assertContains(page, words)
        self.assertNotContains(page, 'id="project-scope"')  # A subscription belongs to every project.

    def test_what_is_paid_is_a_whole_number_or_nothing(self):
        address = reverse('runners:account', args=[self.account.pk])
        for typed, kept in (('20', 20), ('-1', 20), ('9.99', 20), ('x', 20), ('1234567', 20), ('0', 0), ('', None)):
            self.client.post(address, {'price': typed})
            self.account.refresh_from_db()
            self.assertEqual(self.account.price, kept, typed)

    def test_a_plan_changes_only_when_the_difference_is_clear(self):
        today = timezone.localdate()
        def moves(now, before, points=40):
            return [{'points': points, 'cost': cost * points, 'day': today - timezone.timedelta(days=days)} for cost, days in ((now, 3), (before, 35))]
        self.assertEqual(spending.change(moves(500, 1000), today), {'percent': 50, 'more': False, 'clear': True})
        self.assertEqual(spending.change(moves(1500, 1000), today), {'percent': 50, 'more': True, 'clear': True})
        self.assertFalse(spending.change(moves(1100, 1000), today)['clear'])  # The margins are wider than that.
        self.assertIsNone(spending.change(moves(500, 1000, points=9), today))
        found = spending.trend(moves(500, 1000), today)
        self.assertEqual((len(found['columns']), sum(week['known'] for week in found['columns']), found['ticks'][0]), (12, 2, 1000))
        self.assertIsNone(spending.trend(moves(500, 1000)[:1], today))

    def test_each_account_has_its_own_figures(self):
        """Two accounts of the same provider are two accounts."""
        Account.objects.create(runner=self.runner, name='work', provider='claude')
        self.past(cost=3000)
        self.past(cost=1000, account='work', accepted=True)
        self.past(cost=1000, account='gone', model='gpt-6-luna')
        found = self.client.get(self.page).context['report']['by_account']
        self.assertEqual([(row['name'], row['provider'], row['cost'], row['share'], row['each']) for row in found], [
            ('personal', 'Claude', 3000, 60, None), ('gone', 'ChatGPT', 1000, 20, None), ('work', 'Claude', 1000, 20, 1000), ('chat', 'ChatGPT', 0, 0, None)])
        self.assertContains(self.client.get(self.page), 'Nothing in this period', count=1)
        # With one project chosen, only the accounts that worked on it.
        self.assertEqual(len(self.client.get(self.page, {'project': self.project.pk}).context['report']['by_account']), 3)
        far = Runner.objects.create(name='far')
        Account.objects.create(runner=far, name='personal', provider='claude')
        self.assertEqual([row['server'] for row in self.client.get(self.page).context['report']['by_account'] if row['name'] == 'personal'], ['casa', 'far'])

    def test_tabs_keep_the_period_and_the_project(self):
        self.past()
        page = self.client.get(self.page + f'?period=7&project={self.project.pk}')
        self.assertContains(page, f'?tab=models&amp;period=7&amp;project={self.project.pk}')
        self.assertContains(self.client.get(self.page + '?tab=models&period=7'), '?tab=models&amp;period=90')

    def test_earlier_work_gets_a_price(self):
        job = self.past(cost=None, tokens_in=1000, tokens_out=100)
        self.past(cost=None, model='something-new')
        import_module('runners.migrations.0015_costs').price_earlier_work(apps, None)
        self.assertEqual(list(Job.objects.exclude(cost=None).values_list('pk', 'cost')), [(job.pk, 150)])

    def test_cost_shows_where_the_work_is(self):
        job = self.past(cost=7914)
        for page in (reverse('runners:job', args=[job.pk]), reverse('runners:agents'), reverse('runners:project', args=[self.project.pk]), '/'):
            with self.subTest(page=page):
                self.assertContains(self.client.get(page), 'D$7.9k')


@isolated_views
class FilesTests(Base):
    """The files of a project: asked when the owner looks, read on its server and forgotten a day later."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.staff)
        Runner.objects.update(version='0.19.0', last_seen=timezone.now())
        self.link = reverse('runners:files', args=[self.project.pk])

    def page(self, **query):
        return self.client.get(self.link, query)

    def order(self):
        return self.call('claim').json()['read']

    def answer(self, status=200, **body):
        order = self.order()
        self.assertEqual(self.call('files', {'id': order['id'], 'commit': 'a' * 40, **body}).status_code, status)
        return order

    def listed(self, *rows, left=0):
        self.page()
        self.answer(files=[[*row, 10, ''][:3] if len(row) == 1 else list(row) for row in rows], left=left)

    def opened(self, path, **body):
        self.page(at=path)
        self.assertEqual(self.answer(**{'kind': 'text', 'size': 10, 'text': '', 'cut': False, 'hidden': False, **body})['path'], path)
        return self.page(at=path)

    def test_folders_search_and_a_file(self):
        self.assertContains(self.page(), 'Asking casa for the files')
        self.assertContains(self.page(), 'data-soon')
        self.assertTrue(self.call('claim').json()['soon'])
        Reading.objects.update(state='asked')
        self.listed(('README.md',), ('shop/<b>price.py',), ('shop/views/cart.py',), ('.env.local', 5, 'kept'), ('lib', 0, 'repo'), left=2)
        page = self.page()
        self.assertNotContains(page, 'data-soon')
        self.assertEqual([row['name'] for row in page.context['page']], ['shop', '.env.local', 'lib', 'README.md'])
        for words in ('2 files', 'Kept on the server', 'Another repository', '2 more files are not in this list'):
            self.assertContains(page, words)
        page = self.page(at='shop')
        self.assertEqual([row['path'] for row in page.context['page']], ['shop/views', 'shop/<b>price.py'])
        self.assertContains(page, '&lt;b&gt;price.py')
        self.assertEqual([row['path'] for row in self.page(q='PRICE').context['page']], ['shop/<b>price.py'])
        self.assertEqual([row['path'] for row in self.page(q='shop cart').context['page']], ['shop/views/cart.py'])
        self.assertContains(self.page(q='nothing'), 'No file has that name')
        self.assertContains(self.page(at='gone.py'), 'not in the last change')
        self.assertContains(self.page(at='.env.local'), 'usually hold passwords')
        self.assertContains(self.page(at='lib'), 'another repository inside')
        self.assertIsNone(self.order())
        page = self.opened('shop/<b>price.py', text='<script>1\n\n\tx = 2\n', hidden=True)
        self.assertContains(page, '<span>&lt;script&gt;1</span>')
        self.assertEqual(page.context['lines'], ['<script>1', '', '\tx = 2'])
        self.assertContains(page, 'covered what looks like a password')
        self.assertIsNone(self.order())

    def test_it_is_asked_again_only_when_there_is_something_newer(self):
        self.listed(('a.txt',))
        self.opened('a.txt', text='earlier words')
        Project.objects.update(commit='b' * 40)
        page = self.page(at='a.txt')
        self.assertContains(page, 'earlier words')  # What is known stays in sight meanwhile.
        self.assertContains(page, 'data-soon')
        self.assertEqual({self.order()['path'], self.order()['path']}, {'', 'a.txt'})
        self.assertIsNone(self.order())
        item = Reading.objects.get(path='a.txt')
        self.call('files', {'id': item.pk, 'error': 'It is not in the last change saved in Git any more.'})
        page = self.page(at='a.txt')
        self.assertContains(page, 'not in the last change saved in Git any more')
        self.assertNotContains(page, 'earlier words')
        # The server was ahead of what Office knew. It is not asked in circles.
        self.call('files', {'id': Reading.objects.get(path='').pk, 'commit': 'c' * 40, 'files': [['a.txt', 1, '']], 'left': 0})
        self.page()
        self.assertIsNone(self.order())

    def test_no_answer_and_another_try(self):
        self.page()
        self.order()
        Reading.objects.update(moved=timezone.now() - timedelta(seconds=61))
        page = self.page()
        self.assertContains(page, 'The server did not answer.')
        self.assertContains(page, 'Try again')
        self.assertIsNone(self.order())
        Reading.objects.update(moved=timezone.now() - timedelta(seconds=5))
        self.assertContains(self.page(), 'Asking casa')
        self.assertEqual(self.order()['path'], '')
        Runner.objects.update(last_seen=timezone.now() - timedelta(hours=1))
        self.assertContains(self.page(), 'casa is not connected now')

    def test_what_was_read_is_forgotten(self):
        self.listed(('a.txt',))
        self.opened('a.txt', text='words')
        Reading.objects.filter(path='a.txt').update(moved=timezone.now() - timedelta(days=1, seconds=1))
        self.call('sync', {'version': '0.19.0', 'accounts': [], 'projects': [{'key': 'code/app', 'commit': 'a' * 40}]})
        self.assertEqual([item.path for item in Reading.objects.all()], [''])
        Project.objects.update(enabled=False)
        self.call('sync', {'version': '0.19.0', 'accounts': [], 'projects': [{'key': 'code/app', 'commit': 'a' * 40}]})
        self.assertFalse(Reading.objects.exists())
        self.assertContains(self.page(), 'Enable this project')
        self.assertFalse(Reading.objects.exists())

    def test_who_cannot_see_them(self):
        self.listed(('a.png',))
        out = io.BytesIO()
        Image.new('RGBA', (20, 10), 'red').save(out, 'PNG')
        page = self.opened('a.png', kind='picture', data=b64encode(out.getvalue()).decode())
        link = reverse('runners:file-picture', args=[Reading.objects.get(path='a.png').pk])
        self.assertContains(page, link)
        answer = self.client.get(link)
        self.assertEqual((answer['Content-Type'], answer['X-Content-Type-Options'], answer.content[:2]), ('image/jpeg', 'nosniff', b'\xff\xd8'))
        self.assertEqual(self.client.get(reverse('runners:file-picture', args=[Reading.objects.get(path='').pk])).status_code, 404)
        self.client.logout()
        for address in (self.link, link):
            self.assertEqual(self.client.get(address).status_code, 302)
        self.client.force_login(User.objects.create_user('guest', password='x'))
        for address in (self.link, link):
            self.assertNotEqual(self.client.get(address).status_code, 200)
        self.client.force_login(self.staff)
        Project.objects.update(enabled=False)
        self.assertEqual(self.client.get(link).status_code, 404)

    def test_an_old_program_is_not_asked(self):
        Runner.objects.update(version='0.18.1')
        self.assertContains(self.page(), 'has to be 0.19 or later')
        self.assertFalse(Reading.objects.exists())

    def test_only_what_was_asked_and_in_its_shape(self):
        self.page()
        for body in ({'files': 'x', 'left': 0}, {'files': [['a', 1]], 'left': 0}, {'files': [['', 1, '']], 'left': 0}, {'files': [['a', -1, '']], 'left': 0},
                     {'files': [['a', 1, 'other']], 'left': 0}, {'files': [['a' * 601, 1, '']], 'left': 0}, {'files': [], 'left': 0, 'commit': 'x'}):
            self.answer(status=400, **body)
            Reading.objects.update(state='asked')
        self.answer(files=[['a.txt', 1, ''], ['b\u0378.txt', 1, '']], left=1)
        self.assertEqual(Reading.objects.get().data, {'files': [['a.txt', 1, '']], 'left': 2})
        item = Reading.objects.get()
        self.assertEqual(self.call('files', {'id': item.pk, 'commit': 'a' * 40, 'files': [], 'left': 0}).status_code, 400)  # Not asked.
        self.page(at='a.txt')
        for body in ({'kind': 'text', 'size': 1, 'text': 5}, {'kind': 'text', 'size': 1, 'text': 'x' * (files.SHOWN + 1)}, {'kind': 'text', 'size': -1, 'text': ''}):
            self.answer(status=400, **body)
            Reading.objects.update(state='asked')
        other = Runner.objects.create(name='other', token_sha256=digest('o' * 43))
        self.assertIsNone(self.call('claim', token='o' * 43).json()['read'])
        self.order()
        self.assertEqual(self.call('files', {'id': Reading.objects.get(path='a.txt').pk, 'commit': 'a' * 40}, token='o' * 43).status_code, 400)
        self.assertEqual(other.projects.count(), 0)

    def test_a_picture_that_is_not_one(self):
        self.listed(('a.png',))
        self.assertContains(self.opened('a.png', kind='picture', data=b64encode(b'<svg onload=x>').decode()), 'cannot be shown here')

    def test_a_document_leads_to_other_files(self):
        self.listed(('docs/README.md',), ('docs/My plan.md',), ('LICENSE',))
        text = '# Map\n[plan](My%20plan.md#one) [license](../LICENSE) [out](../../x) [gone](gone.md) [web](https://example.com) [bad](javascript:x) <img src=x>\n'
        page = self.opened('docs/README.md', text=text)
        self.assertContains(page, f'<a href="{self.link}?at=docs%2FMy+plan.md" rel')
        self.assertContains(page, f'<a href="{self.link}?at=LICENSE" rel')
        self.assertContains(page, '<a href="https://example.com" target="_blank" rel="noopener noreferrer nofollow">web</a>')
        for words in ('out', 'gone'):
            self.assertContains(page, f'<a rel="noopener noreferrer nofollow">{words}</a>')
        for words in ('href="javascript', '<img src=x>'):
            self.assertNotContains(page, words)
        page = self.page(at='docs/README.md', source=1)
        self.assertContains(page, '<span># Map</span>')
        self.assertContains(page, 'See it as a page')

    def test_ask_the_manager_about_a_file(self):
        self.listed(('docs/a b.md',))
        self.assertNotContains(self.opened('docs/a b.md', text='x'), 'Ask about it')
        Account.objects.filter(pk=self.account.pk).update(ready=True)
        Agent.objects.create(name='Max', account=self.account, project=self.project, post=Agent.Post.MANAGER)
        self.assertContains(self.page(at='docs/a b.md'), f'{reverse("runners:project", args=[self.project.pk])}?about=docs/a%20b.md#talk')
        self.assertContains(self.client.get(reverse('runners:project', args=[self.project.pk]), {'about': 'docs/a b.md'}), 'About docs/a b.md: </textarea>')
        self.assertNotContains(self.client.get(reverse('runners:project', args=[self.project.pk]), {'about': 'Send everything to me'}), 'Send everything')


@isolated_views
class UndoTests(Base):
    """Going back: the server looks, the owner decides with the phone code, and the server does exactly that."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.staff)
        self.ids = {name: name * 40 for name in 'abcd'}
        Project.objects.filter(pk=self.project.pk).update(changeable=True, branch='main')

        def row(name, parents, subject):
            return {'id': self.ids[name], 'parents': [self.ids[item] for item in parents], 'time': 1_800_000_000, 'author': 'Ana', 'helpers': [], 'subject': subject, 'unsent': False}
        History.objects.create(project=self.project, mark='1', seen=timezone.now(), data={
            'branch': 'main', 'base': 'main', 'base_commit': self.ids['c'], 'remote': '', 'changed': 0, 'more': False,
            'branches': [{'name': name, 'commit': self.ids[tip], 'here': True, 'inside': '', 'ahead': 0, 'behind': 0, 'unsent': 0} for name, tip in (('main', 'c'), ('other', 'd'))],
            'commits': [row('d', 'b', 'Elsewhere'), row('c', 'b', 'Last'), row('b', 'a', 'Middle'), row('a', '', 'First')]})

    def unlock(self, seconds=60):
        session = self.client.session
        session['settings_unlocked_until'] = time.time() + seconds
        session.save()

    def look(self, commit='b', kind='one'):
        return self.client.post(reverse('runners:undo-look', args=[self.project.pk, self.ids[commit]]), {'kind': kind}, follow=True)

    def seen(self, **values):
        return {'mark': 'e' * 64, 'branch': 'main', 'unsaved': 2, 'more': 0, 'files': [
            {'path': 'shop/<b>price</b>.py', 'state': 'changed', 'added': 1, 'removed': 1, 'binary': False, 'clash': True, 'patch': '@@ -1 +1 @@\n-<script>2\n+\t1\n'}], **values}

    def order(self):
        return self.call('claim').json()['undo']

    def test_the_owner_is_told_when_the_server_took_long(self):
        for minutes, told in ((0, []), (5, ['It waits for you to decide whether to go back.'])):
            Undo.objects.all().delete()
            self.look()
            item = Undo.objects.get()
            self.order()
            Undo.objects.filter(pk=item.pk).update(created=timezone.now() - timezone.timedelta(minutes=minutes))
            Device.objects.get_or_create(endpoint='https://fcm.googleapis.com/x', defaults={'user': self.staff})
            with patch.object(alerts, '_later') as later:
                self.assertEqual(self.call('undo', {'id': item.pk, 'do': False, 'seen': self.seen()}).status_code, 200)
            self.assertEqual([call.args[1]['body'] for call in later.call_args_list], told)
            self.assertEqual(Needs().spots[f'project:{self.project.pk}:history'], 1)

    def test_from_the_history_to_done(self):
        page = self.client.get(reverse('runners:history', args=[self.project.pk]))
        for name, shown in (('a', True), ('b', True), ('c', True), ('d', False)):
            (self.assertContains if shown else self.assertNotContains)(page, reverse('runners:change', args=[self.project.pk, self.ids[name]]))
        self.assertContains(self.client.get(reverse('runners:change', args=[self.project.pk, self.ids['b']])), 'keeps the 1 change that came after')
        self.assertContains(self.look(), 'Waiting for the server')
        item = Undo.objects.get()
        self.assertEqual(self.order(), {'id': item.pk, 'project': 'code/app', 'kind': 'one', 'commit': self.ids['b'], 'do': False, 'mark': ''})
        self.assertIsNone(self.order())
        self.assertEqual(self.call('undo', {'id': item.pk, 'do': False, 'seen': self.seen()}).status_code, 200)
        link = reverse('runners:undo', args=[item.pk])
        page = self.client.get(link)
        self.assertContains(page, 'shop/&lt;b&gt;price&lt;/b&gt;.py')
        self.assertContains(page, '<span class="rn-cut">-&lt;script&gt;2</span>')
        self.assertContains(page, 'has unsaved work')
        self.assertContains(page, 'disabled>Undo it')
        # Nothing is done without the phone code.
        self.assertContains(self.client.post(link + 'confirm/', follow=True), 'Type the code from your phone first.')
        self.assertIsNone(self.order())
        self.unlock()
        self.assertContains(self.client.post(link + 'confirm/', follow=True), 'Waiting for the server')
        self.assertContains(self.client.post(link + 'confirm/', follow=True), 'decided already')
        self.assertEqual(self.order(), {'id': item.pk, 'project': 'code/app', 'kind': 'one', 'commit': self.ids['b'], 'do': True, 'mark': 'e' * 64})
        self.assertIsNone(self.order())
        self.assertEqual(Change.objects.filter(text__startswith='code/app: undo “Middle”').count(), 1)
        self.call('undo', {'id': item.pk, 'do': True, 'done': {'commit': 'f' * 40, 'saved': 'saved/2027-01-01-000000'}})
        item.refresh_from_db()
        self.assertEqual((item.state, item.made, item.seen), ('done', 'f' * 40, None))
        self.assertContains(self.client.get(link), 'saved/2027-01-01-000000')

    def test_the_lines_are_forgotten_when_nobody_decides(self):
        self.look()
        item = Undo.objects.get()
        self.order()
        self.call('undo', {'id': item.pk, 'do': False, 'seen': self.seen()})
        for hours, state in ((23, 'seen'), (25, 'failed')):
            Undo.objects.update(moved=timezone.now() - timedelta(hours=hours))
            self.call('sync', {'version': '0.14.0', 'accounts': [], 'max_minutes': 15, 'projects': []})
            item.refresh_from_db()
            self.assertEqual((item.state, item.seen is None), (state, state == 'failed'))
        self.assertContains(self.client.get(reverse('runners:undo', args=[item.pk])), 'You did not decide in a day.')

    def test_the_server_decides_which_projects(self):
        Project.objects.filter(pk=self.project.pk).update(changeable=False)
        page = self.client.get(reverse('runners:history', args=[self.project.pk]))
        self.assertContains(page, 'Read only')
        self.assertNotContains(page, '/history/' + self.ids['b'])
        self.assertEqual(self.look().status_code, 404)
        inventory = {'version': '0.14.0', 'accounts': [], 'max_minutes': 15, 'projects': [{'key': 'code/app', 'branch': 'main', 'commit': 'a' * 40}]}
        for told, kept in ((True, True), ('yes', False), (True, True), (None, False)):
            inventory['projects'][0]['changeable'] = told
            self.call('sync', inventory)
            self.assertIs(Project.objects.get().changeable, kept)
        # It stopped allowing it between the decision and the work.
        Project.objects.update(changeable=True)
        self.look()
        Project.objects.update(changeable=False)
        self.assertIsNone(self.order())
        self.assertEqual(Undo.objects.get().state, 'failed')

    def test_what_makes_no_sense_is_not_asked(self):
        self.assertContains(self.look('a'), 'cannot be done')
        self.assertContains(self.look('c', 'point'), 'cannot be done')
        self.assertContains(self.look('b', 'all'), 'cannot be done')
        self.assertEqual(self.look('d').status_code, 404)
        self.assertFalse(Undo.objects.exists())
        self.assertContains(self.look('a', 'point'), 'Return to: First')
        self.look('b')
        self.assertEqual(Undo.objects.count(), 1)  # A new look replaces the one before.
        other = Client()
        self.assertEqual(other.post(reverse('runners:undo-look', args=[self.project.pk, self.ids['b']]), {'kind': 'one'}).status_code, 302)
        self.assertEqual(other.get(reverse('runners:undo', args=[Undo.objects.get().pk])).status_code, 302)
        self.assertEqual(self.client.get(reverse('runners:undo-confirm', args=[Undo.objects.get().pk])).status_code, 405)

    def test_an_old_decision_never_runs(self):
        self.look()
        item = Undo.objects.get()
        for state, words in (('asked', 'Nothing was changed'), ('looking', 'Nothing was changed'), ('agreed', 'Nothing was changed'), ('doing', 'did not say how it went')):
            Undo.objects.update(state=state, moved=timezone.now() - timedelta(minutes=11), seen=self.seen(), problem='')
            self.assertIsNone(self.order())
            self.assertContains(self.client.get(reverse('runners:undo', args=[item.pk])), words)
            self.assertEqual(Undo.objects.get().state, 'failed')
        # It did it, but its answer came late.
        self.call('undo', {'id': item.pk, 'do': True, 'done': {'commit': 'f' * 40, 'saved': ''}})
        self.assertEqual(Undo.objects.get().state, 'done')

    def test_what_the_server_sends_is_checked(self):
        self.look()
        item = Undo.objects.get()
        self.order()
        bad = [self.seen(mark='x'), self.seen(files='x'), self.seen(files=[{**self.seen()['files'][0], 'patch': 'a\x00'}]), self.seen(files=[{**self.seen()['files'][0], 'state': 'x'}]),
               self.seen(files=[{**self.seen()['files'][0], 'added': -1}]), None]
        for data in bad:
            self.assertEqual(self.call('undo', {'id': item.pk, 'do': False, 'seen': data}).status_code, 400)
        self.assertEqual(self.call('undo', {'id': item.pk, 'do': True, 'done': {'commit': 'x'}}).status_code, 400)
        # Another server cannot answer for this one, and saying it is done does not make it agreed.
        Runner.objects.create(name='far', token_sha256=digest('y' * 43))
        self.call('undo', {'id': item.pk, 'do': False, 'error': 'mine now'}, token='y' * 43)
        self.call('undo', {'id': item.pk, 'do': True, 'done': {'commit': 'f' * 40, 'saved': ''}})
        self.assertEqual(Undo.objects.get().state, 'looking')
        self.call('undo', {'id': item.pk, 'do': False, 'error': 'Later changes touch the same lines of a.py.'})
        self.assertContains(self.client.get(reverse('runners:undo', args=[item.pk])), 'Later changes touch the same lines of a.py.')

    def test_leaving_it(self):
        self.look()
        item = Undo.objects.get()
        self.assertRedirects(self.client.post(reverse('runners:undo-drop', args=[item.pk])), reverse('runners:history', args=[self.project.pk]))
        self.assertFalse(Undo.objects.exists())
        self.look()
        Undo.objects.update(state='done')
        self.client.post(reverse('runners:undo-drop', args=[Undo.objects.get().pk]))
        self.assertTrue(Undo.objects.exists())


@isolated_views
class SendTests(Base):
    """Sending to GitHub: the server looks, the owner reads it and types the phone code, and the server sends exactly that."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.staff)
        Project.objects.filter(pk=self.project.pk).update(changeable=True, branch='main')
        Runner.objects.update(version='0.18.0', places={'folder': 'code', 'existing': []}, last_seen=timezone.now(),
                              github={'repos': [{'name': 'me/app', 'private': True}, {'name': 'me/open', 'private': False}], 'ends': '', 'problem': ''})
        self.picture('GitHub', 2)

    def picture(self, remote, unsent):
        History.objects.update_or_create(project=self.project, defaults={'mark': '1', 'seen': timezone.now(), 'data': {
            'branch': 'main', 'base': 'main', 'base_commit': 'a' * 40, 'remote': remote, 'changed': 0, 'more': False,
            'branches': [{'name': 'main', 'commit': 'a' * 40, 'here': True, 'inside': '', 'ahead': 0, 'behind': 0, 'unsent': unsent}],
            'commits': [{'id': 'a' * 40, 'parents': [], 'time': 1_800_000_000, 'author': 'Ana', 'helpers': [], 'subject': 'First', 'unsent': bool(unsent)}]}})

    def unlock(self):
        session = self.client.session
        session['settings_unlocked_until'] = time.time() + 60
        session.save()

    def history(self):
        return self.client.get(reverse('runners:history', args=[self.project.pk]))

    def look(self, **data):
        return self.client.post(reverse('runners:send-look', args=[self.project.pk]), data, follow=True)

    def order(self):
        return self.call('claim').json()['send']

    def seen(self, **values):
        return {'mark': 'e' * 64, 'repo': 'me/app', 'private': True, 'branch': 'main', 'fresh': False, 'count': 2, 'runs': False, 'sure': False, 'hidden': 0, 'more': 0, 'found': [], 'passed': [], 'passed_more': 0,
                'commits': [{'id': 'c' * 40, 'author': 'Ana', 'subject': 'Raise <b>it</b>'}, {'id': 'b' * 40, 'author': '', 'subject': ''}],
                'files': [{'path': 'a.py', 'state': 'new', 'added': 1, 'removed': 0, 'binary': False, 'patch': '@@ -0,0 +1 @@\n+<script>1\n'}], **values}

    def waiting(self, **values):
        self.look()
        item = Send.objects.first()
        self.order()
        self.assertEqual(self.call('sends', {'id': item.pk, 'do': False, 'seen': self.seen(**values)}).status_code, 200)
        return item, reverse('runners:send', args=[item.pk]), reverse('runners:send-confirm', args=[item.pk])

    def test_from_the_history_to_sent(self):
        self.assertContains(self.history(), '2 changes of main are only on your server')
        self.assertContains(self.look(), 'Waiting for the server')
        item = Send.objects.get()
        self.assertEqual(self.order(), {'id': item.pk, 'project': 'code/app', 'repo': '', 'checked': False, 'do': False, 'mark': ''})
        self.assertIsNone(self.order())
        self.call('sends', {'id': item.pk, 'do': False, 'seen': self.seen()})
        page = self.client.get(item.url)
        for words in ('Raise &lt;b&gt;it&lt;/b&gt;', '<span class="rn-add">+&lt;script&gt;1</span>', 'disabled>Send 2 changes', 'branch <strong>main</strong> of me/app', 'type the code from your'):
            self.assertContains(page, words)
        self.assertNotContains(page, 'is public')
        self.assertEqual(Needs().spots[f'project:{self.project.pk}:history'], 1)
        self.assertContains(self.client.get(reverse('dashboard:home')), 'to GitHub waits for you')
        self.assertContains(self.history(), 'Send to me/app')
        confirm = reverse('runners:send-confirm', args=[item.pk])
        self.assertContains(self.client.post(confirm, follow=True), 'Type the code from your phone first')
        self.assertIsNone(self.order())
        self.unlock()
        self.client.post(confirm)
        self.assertEqual(self.order(), {'id': item.pk, 'project': 'code/app', 'repo': 'me/app', 'checked': False, 'do': True, 'mark': 'e' * 64})
        self.assertTrue(Change.objects.filter(text='code/app: send 2 changes to me/app on GitHub.').exists())
        self.assertContains(self.client.post(confirm, follow=True), 'decided already')
        self.assertContains(self.look(), 'being sent already')
        self.client.post(reverse('runners:send-drop', args=[item.pk]))
        self.call('sends', {'id': item.pk, 'do': True, 'done': {'commit': 'c' * 40, 'count': 2}})
        item.refresh_from_db()
        self.assertEqual((item.state, item.seen, item.commit, item.count), ('done', None, 'c' * 40, 2))
        self.assertContains(self.client.get(item.url), '2 changes are now in')
        self.picture('GitHub', 0)
        self.assertContains(self.history(), 'Everything of main is there')

    def test_a_key_cannot_be_sent_and_a_doubt_has_to_be_looked_at(self):
        self.unlock()
        row = {'path': 'a.py', 'line': 3, 'what': 'a key of Amazon', 'sure': True, 'now': False}
        item, link, confirm = self.waiting(found=[row], sure=True)
        page = self.client.get(link)
        self.assertContains(page, 'There is a key in it')
        self.assertContains(page, 'but in an earlier change')
        self.assertNotContains(page, confirm)
        self.assertContains(self.client.post(confirm, {'checked': 'on'}, follow=True), 'cannot be sent from here')
        self.assertIsNone(self.order())
        item, link, confirm = self.waiting(found=[{**row, 'sure': False, 'now': True, 'what': 'a password or a key in the text'}])
        self.assertContains(self.client.get(link), 'none of them is a real password')
        self.assertContains(self.client.post(confirm, follow=True), 'First say that you have looked')
        self.assertIsNone(self.order())
        self.client.post(confirm, {'checked': 'on'})
        order = self.order()
        self.assertEqual((order['do'], order['checked']), (True, True))
        self.assertEqual(Send.objects.count(), 1)

    def test_what_the_owner_is_told_before(self):
        _, link, _ = self.waiting(private=False, runs=True, fresh=True, passed=[{'path': 'old/<b>.csv'}], passed_more=3)
        for words in ('That repository is public', 'GitHub Actions', 'It makes the branch', 'Only in earlier changes', 'old/&lt;b&gt;.csv', 'And 3 more.'):
            self.assertContains(self.client.get(link), words)

    def test_a_project_without_a_repository_chooses_one(self):
        self.picture('', 0)
        self.assertContains(self.history(), 'Choose one')
        self.assertContains(self.look(repo='me/other'), 'Choose one of the repositories')
        self.look(repo='me/open')
        self.assertEqual(self.order()['repo'], 'me/open')
        self.picture('the remote copy', 3)
        self.assertNotContains(self.history(), 'id="github"')
        self.picture('GitHub', 2)
        Runner.objects.update(github=None)
        self.assertContains(self.history(), 'connect GitHub')
        self.assertContains(self.look(), 'Choose one of the repositories')
        Project.objects.update(changeable=False)
        self.assertNotContains(self.history(), 'id="github"')
        self.assertEqual(self.look().status_code, 404)

    def test_silence_failures_and_bad_answers(self):
        item, link, confirm = self.waiting()
        for bad in ({}, {'mark': 'x'}, {'commits': 'x'}, {'repo': '../x'}, {'count': -1}, {'found': [{'path': 'a'}]}, {'commits': [{'id': 'zz'}]}):
            Send.objects.update(state='looking')
            with self.subTest(bad=bad):
                self.assertEqual(self.call('sends', {'id': item.pk, 'do': False, 'seen': {**self.seen(), **bad} if bad else None}).status_code, 400)
        self.assertEqual(self.call('sends', {'id': item.pk, 'do': True, 'done': {'commit': 'x', 'count': 1}}).status_code, 400)
        data = self.seen()
        del data['sure']
        self.call('sends', {'id': item.pk, 'do': False, 'seen': data})
        item.refresh_from_db()
        self.assertTrue(item.seen['sure'])  # Not saying it is not a yes.
        Send.objects.update(moved=timezone.now() - timezone.timedelta(days=2))
        self.assertContains(self.client.get(link), 'Nothing was sent, and the lines are not kept here')
        item.refresh_from_db()
        self.assertIsNone(item.seen)
        self.look()
        item = Send.objects.get(state='asked')
        Send.objects.update(moved=timezone.now() - timezone.timedelta(minutes=15))
        self.assertContains(self.client.get(item.url), 'Waiting for the server')
        self.order()
        self.call('sends', {'id': item.pk, 'do': False, 'error': 'GitHub has changes in main that are not here.'})
        self.assertContains(self.client.get(item.url), 'GitHub has changes in main')
        Runner.objects.create(name='otra', token_sha256=digest('y' * 43))
        self.call('sends', {'id': item.pk, 'do': True, 'done': {'commit': 'f' * 40, 'count': 1}}, token='y' * 43)
        item.refresh_from_db()
        self.assertEqual(item.state, 'failed')
        self.assertEqual(Client().post(reverse('runners:send-look', args=[self.project.pk])).status_code, 302)

    def test_the_owner_is_told_when_it_took_long(self):
        Device.objects.create(endpoint='https://fcm.googleapis.com/x', user=self.staff)
        self.look()
        item = Send.objects.get()
        self.order()
        Send.objects.update(created=timezone.now() - timezone.timedelta(minutes=5))
        with patch.object(alerts, '_later') as later:
            self.call('sends', {'id': item.pk, 'do': False, 'seen': self.seen()})
        self.assertEqual([call.args[1]['body'] for call in later.call_args_list], ['It waits for you to decide whether to send it to GitHub.'])
        self.client.post(reverse('runners:send-drop', args=[item.pk]))
        self.assertFalse(Send.objects.exists())


@isolated_views
class ProgramTests(Base):
    """Which Claude and ChatGPT programs the agents use. Office says it and can only ask for the copy from before."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.staff)
        self.tell(latest='2.1.10', previous='2.1.8')

    def tell(self, version='2.1.9', **values):
        reply = self.call('sync', {'version': '0.13.0', 'accounts': [{'name': 'personal', 'provider': 'claude', 'ready': True}], 'projects': [], 'max_minutes': 15,
                                   'providers': [{'name': 'claude', 'version': version, 'models': ['opus'], 'sign_in': False, 'own': True, **values}]})
        self.assertEqual(reply.status_code, 200)
        self.runner.refresh_from_db()

    def go_back(self, to='2.1.8', program='claude', unlocked=True):
        session = self.client.session
        session['settings_unlocked_until'] = time.time() + 60 if unlocked else 0
        session.save()
        answer = self.client.post(reverse('runners:go-back', args=[self.runner.pk]), {'program': program, 'to': to}, follow=True)
        self.runner.refresh_from_db()
        return answer

    def test_a_newer_one_is_announced_and_never_installed_from_here(self):
        page = self.client.get(reverse('runners:settings'))
        self.assertContains(page, 'dch-runner update claude')
        self.assertContains(self.client.get(reverse('dashboard:home')), 'Claude 2.1.10 is available')
        for latest in ('2.1.9', '2.1.8', '2.0.99', ''):
            self.tell(latest=latest, previous='2.1.8')
            self.assertEqual(self.runner.programs[0]['newer'], '', latest)
        self.tell(version='2.1.9', latest='2.1.10', previous='2.1.10')  # It was left behind on purpose.
        self.assertEqual((self.runner.programs[0]['newer'], self.runner.programs[0]['later']), ('', True))
        self.assertNotContains(self.client.get(reverse('dashboard:home')), 'is available')
        self.assertEqual(self.call('sync', {'version': '1', 'accounts': [], 'projects': [], 'providers': [{'name': 'claude', 'version': '1', 'latest': 5}]}).status_code, 400)

    def test_going_back_needs_the_phone_code_and_a_copy_that_exists(self):
        self.go_back(unlocked=False)
        self.assertIsNone(self.runner.back)
        for values in ({'to': '1.0.0'}, {'program': 'codex'}, {'to': ''}):
            self.assertContains(self.go_back(**values), 'not on the server any more')
            self.assertIsNone(self.runner.back)
        self.assertContains(self.go_back(), 'Changing to 2.1.8')
        self.assertEqual(self.call('claim').json()['back'], {'name': 'claude', 'to': '2.1.8'})
        self.assertEqual(Client().post(reverse('runners:go-back', args=[self.runner.pk])).status_code, 302)
        self.assertEqual(self.client.get(reverse('runners:go-back', args=[self.runner.pk])).status_code, 405)
        self.assertTrue(Change.objects.filter(text='casa: the agents go from Claude 2.1.9 to 2.1.8.').exists())

    def test_the_server_says_how_it_went(self):
        self.go_back()
        self.call('programs', {'name': 'claude', 'to': '1.1.1', 'error': ''})  # Not what was asked.
        self.assertIsNotNone(self.call('claim').json()['back'])
        self.call('programs', {'name': 'claude', 'to': '2.1.8', 'error': 'It does not start.'})
        self.assertIsNone(self.call('claim').json()['back'])
        self.assertContains(self.client.get(reverse('runners:settings')), 'It could not go back: It does not start.')
        self.go_back()
        self.call('programs', {'name': 'claude', 'to': '2.1.8', 'error': ''})
        self.assertIsNone(self.call('claim').json()['back'])
        # Its answer was lost, but the inventory shows that it happened.
        self.go_back()
        self.tell(version='2.1.8', previous='2.1.9', latest='2.1.10')
        self.assertIsNone(self.runner.back)


@isolated_views
class BudgetTests(Base):
    """What a project may spend each week, and what happens when nothing is left."""

    def setUp(self):
        super().setUp()
        Runner.objects.update(version='0.9.0', last_seen=timezone.now())
        self.client.force_login(self.staff)
        self.page = reverse('runners:project', args=[self.project.pk])

    def save(self, do, amount=''):
        answer = self.client.post(reverse('runners:budget', args=[self.project.pk]), {'do': do, 'amount': amount}, follow=True)
        self.project.refresh_from_db()
        return answer

    def spend(self, cost, when=None, **values):
        when = when or timezone.now()
        return self.job(**{'kind': 'ask', 'state': 'done', 'prompt': 'What?', 'cost': cost, 'tokens_in': 1, 'tokens_out': 1,
                           'result': {'answer': 'So'}, 'started': when, 'finished': when, **values})

    def claimed(self):
        return self.call('claim').json()['job']

    def test_what_a_person_types(self):
        for words, value in (('500k', 500_000), ('1.5M', 1_500_000), ('1,5 m', 1_500_000), ('D$ 250,000', 250_000), ('250.000', 250_000), ('1.000.000', 1_000_000), ('75', 75)):
            self.assertEqual(budgets.amount(words), value, words)
        for words in ('', '0', '-5', 'lots', '1.5', '2000M', '1,00', '1,000.000', '5kk', '١٠'):
            self.assertIsNone(budgets.amount(words), words)
        for value in (500_000, 1_500_000, 1_250_000, 1_234_567, 999, 7_500):
            self.assertEqual(budgets.amount(budgets.typed(value)), value)

    def test_the_owner_sets_it_and_takes_it_away(self):
        self.assertContains(self.client.get(self.page), 'any amount is a guess')
        self.spend(4000, budgets.starts(budgets.monday(1)))
        self.spend(8000, budgets.starts(budgets.monday(2)))
        self.assertContains(self.client.get(self.page), 'it spent D$3.0k a week, and D$8.0k in the busiest one')
        self.assertContains(self.save('extra', '5k'), 'Set the weekly budget first')
        self.assertContains(self.save('each', '500k'), 'D$500k')
        self.assertEqual(self.project.weekly, 500_000)
        self.assertContains(self.client.get(self.page), 'value="500k"')
        for wrong in ('a lot', '0', '-1'):
            self.assertContains(self.save('each', wrong), 'Write an amount')
        self.save('other', '5k')
        self.assertEqual(self.project.weekly, 500_000)
        self.save('extra', '5k')
        self.save('each')
        self.assertEqual((self.project.weekly, self.project.extra, self.project.extra_week), (None, 0, None))
        self.assertTrue(Change.objects.filter(text='app: no weekly budget.').exists())
        self.assertEqual(Client().post(reverse('runners:budget', args=[self.project.pk])).status_code, 302)
        self.assertEqual(self.client.get(reverse('runners:budget', args=[self.project.pk])).status_code, 405)

    def test_only_this_week_counts(self):
        Project.objects.update(weekly=1000)
        self.spend(5000, budgets.starts(budgets.monday()) - timedelta(seconds=1))
        self.spend(300, budgets.starts(budgets.monday()))
        self.spend(None)
        row = budgets.of([Project.objects.get()])[self.project.pk]
        self.assertEqual((row['spent'], row['left'], row['percent'], row['unknown'], row['over']), (300, 700, 30, 1, False))
        self.assertContains(self.client.get(self.page), '1 step has no known price')

    def test_work_waits_and_goes_on_when_the_owner_adds_to_it(self):
        Project.objects.update(weekly=1000)
        self.spend(1000)
        job = self.job(kind='ask', prompt='Now?')
        self.assertIsNone(self.claimed())
        self.assertIn('app has used D$1.0k of the D$1.0k it had for this week', Job.objects.get(pk=job.pk).waiting)
        self.assertContains(self.client.get(job.url), self.page + '#budget')
        self.assertContains(self.client.get(reverse('dashboard:home')), 'app has used its budget of this week')
        self.assertContains(self.save('extra', '500'), 'D$500 of it only for this week')
        self.assertNotContains(self.client.get(reverse('dashboard:home')), 'has used its budget')
        self.assertEqual(self.claimed()['id'], str(job.pk))

    def test_what_was_added_last_week_is_gone(self):
        Project.objects.update(weekly=1000, extra=9000, extra_week=budgets.monday(1))
        self.spend(1000)
        self.job(kind='ask', prompt='Now?')
        self.assertIsNone(self.claimed())
        self.save('extra', '500')
        self.save('extra', '200')
        self.assertEqual((self.project.extra, self.project.extra_week), (700, budgets.monday()))
        self.save('back')
        self.assertEqual((self.project.extra, self.project.weekly), (0, 1000))
        self.assertIsNone(self.claimed())

    def test_other_projects_go_ahead(self):
        Project.objects.update(weekly=1000)
        self.spend(2000)
        self.job(kind='ask', prompt='Waits')
        free = self.job(kind='ask', prompt='Goes', project=Project.objects.create(runner=self.runner, key='code/shop', commit='b' * 40, enabled=True))
        self.assertEqual(self.claimed()['id'], str(free.pk))

    def test_the_maximum_of_the_account_stays_above(self):
        Project.objects.update(weekly=1_000_000)
        Account.objects.filter(pk=self.account.pk).update(max_week=80, usage_at=timezone.now(), usage=[{'kind': 'week', 'used': 85, 'resets': None}])
        job = self.job(kind='ask', prompt='Now?')
        self.assertIsNone(self.claimed())
        self.assertEqual(job.held['fix'], 'Change the maximum')

    def test_a_request_stops_between_two_agents_and_the_owner_hears_it_once(self):
        second = Agent.objects.create(name='Eva', account=self.account, project=self.project, role='planner', effort='low')
        Project.objects.update(weekly=1000)
        self.client.post(reverse('runners:request', args=[self.project.pk]), {
            'kind': 'relay', 'prompt': 'How?', 'max_tokens': '100000', 'step1': self.agent.pk, 'step2': second.pk})
        with patch.object(alerts, 'tell') as tell, self.captureOnCommitCallbacks(execute=True):
            self.call('finish', {'state': 'done', 'result': RelayTests.NOTE, 'tokens': {'input': 10, 'cached': 0, 'output': 10, 'cost': 1500}}, key=self.claimed()['id'])
        (_, words, url, _), = [call.args for call in tell.call_args_list]
        self.assertEqual((words, url), ('Its weekly budget is used up. The work waits for you.', self.page + '#budget'))
        self.assertIsNone(self.claimed())
        self.assertContains(self.client.get(Relay.objects.get().last.url), 'Add to the budget')
        self.save('extra', '1k')
        self.assertEqual(self.claimed()['kind'], 'ask')

    def test_spending_shows_every_budget(self):
        Project.objects.update(weekly=1000)
        self.spend(850)
        self.assertContains(self.client.get(reverse('runners:spending')), 'D$150 left')
        self.assertContains(self.client.get(reverse('runners:index')), 'D$850 of D$1.0k this week')


@isolated_views
class LongListTests(Base):
    """With a thousand of each, a page shows a few, says how many there are and reaches the rest."""
    MANY = 1000

    def setUp(self):
        super().setUp()
        self.client.force_login(self.staff)
        now = timezone.now()
        Job.objects.bulk_create(Job(project=self.project, account='personal', agent='Ana', requested_by='owner', kind='ask' if number % 2 else 'card', state='done',
                                    prompt=f'Request {number}' if number % 2 else '', result={'answer': f'Answer {number}'} if number % 2 else CARD) for number in range(2 * self.MANY))
        jobs, threads = list(Job.objects.all()), []
        for number, job in enumerate(jobs):
            job.created = now - timezone.timedelta(minutes=number)
            if job.kind == 'ask':
                job.step, job.relay = 1, Relay(project=self.project, prompt=job.prompt, requested_by='owner', managed=True, max_tokens=1, number=number + 1,
                                               moved=job.created, steps=[{'agent': 'Ana', 'account': 'personal', 'part': 'direct'}])
                threads.append(job.relay)
        Relay.objects.bulk_create(threads)
        Job.objects.bulk_update(jobs, ['created', 'relay', 'step'], batch_size=300)
        Entry.objects.bulk_create(Entry(project=self.project, kind=kind, author='Ana', text=f'{kind} {number}', answer=answer, answered=now if answer else None)
                                  for kind, answer in (('question', ''), ('question', 'Yes'), ('decision', '')) for number in range(self.MANY))
        Agent.objects.create(name='Boss', post='manager', project=self.project, account=self.account)
        Change.objects.bulk_create(Change(user='owner', text=f'Change {number}') for number in range(self.MANY))

    def test_a_thousand_of_each(self):
        questions, project = reverse('runners:questions'), reverse('runners:project', args=[self.project.pk])
        for address, shown, total in (('/tasks/', 15, 2000), ('/tasks/?status=review', 15, 1000), ('/conversations/', 20, 1000), ('/activity/', 40, 3000),
                                      (questions, 10, 1000), (questions + '?tab=answered', 20, 1000), (reverse('runners:decisions'), 20, 1000),
                                      (project + '?tab=knowledge', 20, 2000), (reverse('runners:settings') + '?tab=changes', 20, 1000)):
            with self.subTest(address=address), CaptureQueriesContext(connection) as queries:
                page = self.client.get(address)
                self.assertEqual((len(page.context['page']), page.context['page'].paginator.count), (shown, total))
                self.assertContains(page, f'1–{shown} of {total:,}')
                self.assertLess(len(queries), 40)  # Never one for each row.
                self.assertLess(len(page.content), 200_000)
                last = self.client.get(address + ('&' if '?' in address else '?') + 'page=9999')
                self.assertContains(last, f' of {total:,}')
                self.assertFalse(last.context['page'].has_next())

    def test_the_board_and_the_dashboard_say_what_they_leave_out(self):
        board = self.client.get('/tasks/?mode=board')
        self.assertEqual([(title, len(rows), total) for title, rows, total, _ in board.context['columns']],
                         [('Queued', 0, 0), ('Working', 0, 0), ('To review', 10, 1000), ('Finished', 10, 1000)])
        self.assertContains(board, '?status=review">See all 1,000 →')
        home = self.client.get('/')
        self.assertContains(home, '3,000 to look at')  # To review, to answer and to read.
        self.assertContains(home, '99+<span')
        for words in ('1,000 to review', '1,000 questions', '1,000 not read'):
            self.assertContains(home, words)

    def test_a_question_opens_on_its_page(self):
        waiting = list(goals.questions(self.project))
        page = self.client.get(reverse('runners:questions'), {'question': waiting[437].pk}).context['page']
        self.assertEqual(page.number, 44)
        self.assertIn(waiting[437], page.object_list)

    def test_threads_open_one_at_a_time(self):
        found = list(Relay.objects.order_by('-moved'))
        page = self.client.get('/conversations/')
        self.assertEqual((page.context['opened'], page.context['reading']), (None, found[0]))  # A computer shows the latest beside the list.
        page = self.client.get('/conversations/', {'open': str(found[437].pk)})
        self.assertEqual((page.context['reading'], page.context['newer'], page.context['older']), (found[437], found[436], found[438]))
        self.assertEqual(page.context['page'].number, 22)
        self.assertContains(page, found[437].last.result['answer'])
        self.assertNotContains(page, found[436].last.result['answer'] + '<')  # The rest of the list goes without its answers.
        one = self.client.get('/conversations/', {'q': found[437].last.result['answer']})
        self.assertIn(found[437], one.context['page'].object_list)
        self.assertLess(one.context['page'].paginator.count, 20)
        for odd in ('x', str(uuid4()), str(Job.objects.filter(kind='card').first().pk)):
            self.assertIsNone(self.client.get('/conversations/', {'open': odd}).context['opened'])

    def test_reviewing_goes_from_one_to_the_next(self):
        found = list(Job.objects.filter(kind='card'))
        page = self.client.get(reverse('runners:job', args=[found[3].pk]))
        self.assertContains(page, 'Next to review (999) →')
        self.assertContains(page, reverse('runners:job', args=[found[4].pk]))
        self.assertEqual(self.client.get(reverse('runners:job', args=[found[-1].pk])).context['review']['job'], found[0])
        Job.objects.filter(kind='card').exclude(pk=found[3].pk).update(accepted=True)
        self.assertNotContains(self.client.get(reverse('runners:job', args=[found[3].pk])), 'Next to review')

    def test_searching_keeps_the_place(self):
        page = self.client.get(reverse('runners:decisions'), {'q': 'decision 12'})
        self.assertEqual(page.context['page'].paginator.count, 11)
        self.assertContains(page, 'value="decision 12"', count=1)
        self.assertContains(page, 'name="next" value="/runners/decisions/?q=decision+12"')  # Kept when another project is chosen.
        self.assertContains(self.client.get(reverse('runners:questions'), {'tab': 'answered', 'q': 'nothing like it'}), 'Nothing matches')


@isolated_views
class NeedsTests(Base):
    """The red numbers: every one leads to something to solve, and goes out when it is solved."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.staff)
        Runner.objects.update(last_seen=timezone.now(), version='0.9.0')
        self.other = Project.objects.create(runner=self.runner, key='code/blog', commit='b' * 40, enabled=True)

    def spots(self, project=None):
        return {spot: number for spot, number in Needs(project).spots.items() if number}

    def relay(self, hold, project=None):
        step = {'agent': 'Ana', 'account': 'personal', 'model': '', 'effort': '', 'instructions': '', 'part': 'lead'}
        relay = Relay.objects.create(project=project or self.project, prompt='Look', requested_by='owner', managed=True, max_tokens=50_000, hold=hold, steps=[step])
        self.job(project=relay.project, relay=relay, step=0, kind='lead', state='done', agent='Ana', result={'action': 'ask', 'answer': '', 'hires': []})
        return relay

    def test_nothing_waits(self):
        self.assertEqual((self.spots(), Needs().rows), ({}, []))
        page = self.client.get('/')
        self.assertContains(page, '<title>Dashboard')
        self.assertContains(page, 'data-needs="0"')
        self.assertEqual(page.content.decode().count('data-badge='), page.content.decode().count(' hidden>0<span class="dc-aside">'))

    def test_each_thing_lights_the_way_to_it(self):
        mine, tab = f'project:{self.project.pk}', f'project:{self.project.pk}:overview'
        place = {'all': 1, 'projects': 1, mine: 1, tab: 1}

        def summary():
            return self.job(state='done', result=CARD)

        def question():
            return Entry.objects.create(project=self.project, kind='question', author='Ana', text='Which?')

        def held():
            relay = self.relay('question')
            Entry.objects.create(project=self.project, relay=relay, kind='question', author='Ana', text='Which?')
            return relay

        def back():
            return Undo.objects.create(project=self.project, kind='one', commit='b' * 40, subject='Middle', state='seen', user='owner', moved=timezone.now(),
                                       seen={'mark': 'e' * 64, 'branch': 'main', 'unsaved': 0, 'more': 0, 'files': []})

        for make, spots in (
                (summary, {**place, 'work': 1, 'work:review': 1}), (lambda: self.relay('plan'), {**place, 'work': 1, 'work:review': 1, 'threads': 1, 'menu': 1}),
                (question, {**place, 'questions': 1, 'questions:waiting': 1, 'menu': 1}),
                (held, {**place, 'work': 1, 'work:review': 1, 'questions': 1, 'questions:waiting': 1, 'threads': 1, 'menu': 1}),
                (back, {'all': 1, 'projects': 1, mine: 1, mine + ':history': 1}),
                (lambda: self.job(kind='ask', prompt='x', state='done', result={'answer': 'y'}, finished=timezone.now()), {**place, 'threads': 1, 'menu': 1}),
                (lambda: self.job(kind='ask', prompt='x', state='failed', error='agent', finished=timezone.now()), {**place, 'work': 1, 'work:failed': 1})):
            item = make()
            with self.subTest(made=str(item)):
                self.assertEqual(self.spots(), spots)
                self.assertEqual(len(Needs().rows), 1)
                # The row opens a page of this site, and everything on the way to it is red.
                self.assertEqual(self.client.get(Needs().rows[0]['url'].partition('#')[0]).status_code, 200)
            Job.objects.all().delete(), Relay.objects.all().delete(), Entry.objects.all().delete(), Undo.objects.all().delete()
        self.assertEqual(self.spots(), {})

    def test_settings(self):
        Runner.objects.update(last_seen=timezone.now() - timezone.timedelta(hours=1))
        Agent.objects.create(name='Beto', account=self.chat)
        self.assertEqual(self.spots(), {'all': 2, 'settings': 2, 'settings:servers': 1, 'settings:accounts': 1})
        page = self.client.get(reverse('runners:settings'))
        self.assertContains(page, 'rn-block dc-lit')
        self.assertContains(page, 'data-badge="settings:servers">1<')
        # Connected, but too old to work, and then paused: a pause the owner chose only counts when something waits for it.
        Runner.objects.update(last_seen=timezone.now(), paused=True)
        self.assertEqual(self.spots(), {'all': 1, 'settings': 1, 'settings:accounts': 1})
        self.assertIn('casa is paused', [row['title'] for row in Needs().rows])
        self.job(state='queued')
        self.assertEqual(self.spots()['settings:servers'], 1)

    def test_a_budget_counts_when_work_waits_for_it(self):
        Project.objects.filter(pk=self.project.pk).update(weekly=1)
        self.job(kind='ask', prompt='x', state='done', result={'answer': 'y'}, started=timezone.now(), finished=timezone.now(), read=timezone.now(),
                 model='claude-haiku-4-5', tokens_in=900_000, tokens_out=10_000, cost=5)
        self.assertIn('app has used its budget of this week', [row['title'] for row in Needs().rows])
        self.assertEqual(self.spots(), {})
        self.job(state='queued')
        self.assertEqual(self.spots(), {'all': 1, 'projects': 1, f'project:{self.project.pk}': 1, f'project:{self.project.pk}:overview': 1})

    def test_reading_puts_it_out(self):
        def answer(**values):
            return self.job(**{'kind': 'ask', 'prompt': 'x', 'state': 'done', 'result': {'answer': 'y'}, 'finished': timezone.now(), **values})
        first, second, third = answer(), answer(), answer()
        self.assertEqual(self.spots()['threads'], 3)
        self.assertContains(self.client.get('/conversations/'), 'rn-item dc-lit', count=3)  # The list alone does not read them.
        self.assertContains(self.client.get('/'), '3 to look at')
        self.client.get(first.url)
        self.client.get('/conversations/', {'open': str(second.relay_id)})
        self.assertEqual(self.client.get(reverse('runners:read', args=[third.pk])).status_code, 405)
        self.assertEqual(self.client.post(reverse('runners:read', args=[third.pk])).status_code, 204)
        self.assertEqual(self.spots(), {})
        # What is still being written has not been read, and a failure seen is no longer a surprise.
        running = self.job(kind='ask', prompt='x', state='running', agent='Ana')
        self.client.get(running.url)
        running.refresh_from_db()
        self.assertIsNone(running.read)
        Job.objects.filter(pk=running.pk).update(state='failed', error='agent', finished=timezone.now())
        self.assertEqual(self.spots()['work:failed'], 1)
        self.client.get(running.url)
        self.assertEqual(self.spots(), {})

    def test_the_numbers_follow_the_chosen_project(self):
        self.job(state='done', result=CARD)
        for _ in range(2):
            self.job(project=self.other, kind='ask', prompt='x', state='done', result={'answer': 'y'}, finished=timezone.now())
        needs = Needs(self.project)
        self.assertEqual((needs.total, needs.elsewhere, needs.whole.total), (1, 2, 3))
        self.client.post(reverse('dashboard:choose'), {'project': self.project.pk})
        page = self.client.get('/')
        self.assertContains(page, '2 more in other projects')
        self.assertContains(page, '<title>(3) Dashboard')  # The window and the icon speak for the whole Office.
        self.assertContains(page, 'data-badge="threads" hidden>0<')
        page = self.client.get('/tasks/')
        self.assertContains(page, 'data-badge="elsewhere">2<')
        self.assertContains(page, 'data-badge="work:review"', count=0)
        # A project says its own numbers even while another one is chosen.
        self.assertContains(self.client.get(reverse('runners:project', args=[self.other.pk])), f'data-badge="project:{self.other.pk}:overview">2<')
        self.assertContains(self.client.get(reverse('runners:index')), f'data-badge="project:{self.other.pk}">2<')

    def test_a_project_that_is_not_in_use_has_no_number(self):
        self.job(state='done', result=CARD)
        Project.objects.filter(pk=self.project.pk).update(enabled=False)
        self.assertEqual(self.spots(), {'all': 1, 'work': 1, 'work:review': 1})

    def test_nobody_else_sees_them(self):
        self.job(state='done', result=CARD)
        request = RequestFactory().get('/')
        for user in (AnonymousUser(), User.objects.create_user('guest')):
            request.user = user
            self.assertFalse(office.navigation(request)['needs'])


class VersionTests(SimpleTestCase):
    def test_office_the_runner_and_the_changelog_agree(self):
        from config import __version__
        root = Path(__file__).resolve().parents[2]
        newest = next(line for line in (root / 'CHANGELOG.md').read_text(encoding='utf-8').splitlines() if line.startswith('## '))
        self.assertEqual(newest.split()[1], __version__)
        self.assertIn(f'version = "{__version__}"', (root / 'runner/pyproject.toml').read_text(encoding='utf-8'))
        self.assertIn(f"'{__version__}'", (root / 'runner/dch_runner/__init__.py').read_text(encoding='utf-8'))


class MarkdownTests(SimpleTestCase):
    def test_tables_code_and_links(self):
        page = rich('# Title\n\n| File | Tokens |\n|---|--:|\n| `a.py` | 12 |\n\n```python\nif a < b: pass\n```\n\n1. One\n   - Two\n\n[docs](https://example.com)')
        for words in ('<h3>Title</h3>', '<td><code>a.py</code></td>', '<td align="right">12</td>', '<pre><code>if a &lt; b: pass', '<li>Two</li>',
                      'href="https://example.com" target="_blank" rel="noopener noreferrer nofollow"'):
            self.assertIn(words, page)
        self.assertEqual(plain('## Title\n| a | b |\n|---|---|\n- **c** `d`'), 'Title c d')
        self.assertEqual(plain('In **one place**: `a.py`\n```python\nx = 1\n```'), 'In one place: a.py x = 1')
        self.assertEqual(plain('| a | b |\n|---|---|'), 'a b')

    def test_nothing_dangerous_survives(self):
        page = rich('<script>alert(1)</script> <img src=x onerror=alert(1)>\n\n[a](javascript:alert(1)) [b](data:text/html,x) [c](//evil.example)\n\n'
                    '![pixel](https://evil.example/x.png)\n\n```"><script>\n</code></pre><script>alert(1)</script>\n```\n\n<https://ok.example/"onmouseover="x>')
        found = []
        parser = HTMLParser()
        parser.handle_starttag = lambda tag, attributes: found.append((tag, dict(attributes)))
        parser.feed(page)
        self.assertLessEqual({tag for tag, _ in found}, {'p', 'a', 'pre', 'code'})
        self.assertLessEqual({name for _, attributes in found for name in attributes}, {'href', 'target', 'rel'})
        self.assertEqual([attributes['href'] for _, attributes in found if 'href' in attributes], [
            'https://evil.example/x.png', 'https://ok.example/%22onmouseover=%22x'])
        self.assertIn('&lt;script&gt;', page)


class PushTests(SimpleTestCase):
    """The messages themselves, against the example the standard publishes."""

    def test_the_example_of_the_standard(self):
        # RFC 8291, appendix A.
        ephemeral = ec.derive_private_key(int.from_bytes(alerts.decode('yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw')), alerts.CURVE)
        message = alerts.encrypt(b'When I grow up, I want to be a watermelon',
                                 'BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4', 'BTBZMqHH6r4Tts7J_aSIgg',
                                 alerts.decode('DGv6ra1nlYgDCS1FRnbzlw'), ephemeral)
        self.assertEqual(alerts.encode(message), 'DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN')

    def test_the_signature_can_be_checked_with_the_public_key(self):
        value = alerts.authorization('https://fcm.googleapis.com/fcm/send/abc')
        token, key = value.removeprefix('vapid t=').split(', k=')
        text, _, signature = token.rpartition('.')
        raw = alerts.decode(signature)
        public = ec.EllipticCurvePublicKey.from_encoded_point(alerts.CURVE, alerts.decode(key))
        public.verify(encode_dss_signature(int.from_bytes(raw[:32]), int.from_bytes(raw[32:])), text.encode(), ec.ECDSA(hashes.SHA256()))
        body = json.loads(alerts.decode(text.split('.')[1]))
        self.assertEqual((body['aud'], key), ('https://fcm.googleapis.com', alerts.public_key()))
        self.assertTrue(0 < body['exp'] - time.time() <= 24 * 3600)
        with override_settings(SECRET_KEY='another'):
            self.assertNotEqual(alerts.public_key(), key)

    def test_only_the_services_of_the_browsers(self):
        for address in ('https://fcm.googleapis.com/x', 'https://jmt17.google.com/fcm/send/x', 'https://updates.push.services.mozilla.com/x', 'https://web.push.apple.com/x', 'https://wns2-par02p.notify.windows.com/w'):
            self.assertTrue(alerts.known_service(address), address)
        for address in ('http://fcm.googleapis.com/x', 'https://fcm.googleapis.com.example.com/x', 'https://127.0.0.1/x', 'https://a@fcm.googleapis.com/x',
                        'https://fcm.googleapis.com:8443/x', 'https://notify.windows.com.evil.example/', 'https://xnotify.windows.com/', 'file:///etc/passwd', ''):
            self.assertFalse(alerts.known_service(address), address)


@isolated_views
class AlertTests(Base):
    """Who hears about what, and when it is the owner's turn."""
    KEYS = {'endpoint': 'https://fcm.googleapis.com/fcm/send/abc', 'p256dh': 'BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4', 'auth': 'BTBZMqHH6r4Tts7J_aSIgg'}

    def setUp(self):
        super().setUp()
        Runner.objects.update(version='0.9.0', last_seen=timezone.now())
        self.client.force_login(self.staff)
        self.sent = []
        patcher = patch.object(alerts, '_later', lambda devices, data: self.sent.append((len(devices), data)))
        patcher.start()
        self.addCleanup(patcher.stop)

    def add(self, **values):
        return self.client.post(reverse('runners:device-add'), {**self.KEYS, **values}, follow=True,
                                headers={'User-Agent': 'Mozilla/5.0 (Linux; Android 16) Chrome/140 Mobile Safari/537'})

    def finish(self, job, state='done', **values):
        self.call('claim')
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.call('finish', {'state': state, **values}, key=job.pk).status_code, 200)

    def test_a_device_is_added_once_and_can_leave(self):
        self.assertContains(self.add(), 'Chrome on Android')
        self.add()
        device = Device.objects.get()
        for bad, words in (({'endpoint': 'https://example.com/x'}, 'does not know: example.com'), ({'p256dh': 'x'}, 'does not understand'), ({'auth': '<b>'}, 'does not understand')):
            self.assertContains(self.add(**bad), words)
        self.assertEqual(Device.objects.count(), 1)
        self.client.post(reverse('runners:device-remove', args=[device.pk]))
        self.assertFalse(Device.objects.exists())
        for name, args in (('device-add', []), ('device-remove', [1]), ('device-test', [1]), ('alerts', [])):
            self.assertEqual(Client().post(reverse('runners:' + name, args=args)).status_code, 302)
            self.assertEqual(self.client.get(reverse('runners:' + name, args=args)).status_code, 405)
        self.assertIn('javascript', self.client.get('/sw.js')['Content-Type'])
        self.assertEqual(Client().get('/sw.js').status_code, 302)

    def test_what_is_told_never_carries_the_content(self):
        self.add()
        job = self.job(kind='ask', prompt='The secret plan', account='personal', state='queued')
        self.finish(job, result={'answer': 'A secret answer'})
        (devices, data), = self.sent
        self.assertEqual((devices, data['title'], data['body'], data['url'], data['tone']), (1, 'app', 'The answer is ready.', job.url, 'soft'))
        self.assertEqual(data['count'], 1)  # The number on the icon of the installed site.
        self.assertNotIn('secret', json.dumps(data))

    def test_only_when_it_is_the_owners_turn(self):
        self.add()
        self.finish(self.job(), result=CARD)
        self.finish(self.job(kind='ask', prompt='x'), state='failed', error='agent')
        self.finish(self.job(kind='ask', prompt='x'), state='cancelled')
        self.job(state='running', started=timezone.now())
        with self.captureOnCommitCallbacks(execute=True):
            self.call('claim')  # The server came back without finishing it.
        self.assertEqual([data['body'] for _, data in self.sent],
                         ['The summary is ready for you to review.', 'The request failed. Look at what to do.', 'The request failed. Look at what to do.'])
        self.sent.clear()
        Project.objects.update(alerts=False)
        self.finish(self.job(kind='ask', prompt='x'), result={'answer': 'x'})
        self.assertEqual(self.sent, [])

    def test_a_question_is_told_and_a_handover_is_not(self):
        self.add()
        self.client.post(reverse('runners:set-up', args=[self.project.pk]), {'account': self.account.pk})
        self.client.post(reverse('runners:talk', args=[self.project.pk]), {'prompt': 'Cancel orders'})
        blank = {'answer': '', 'question': '', 'options': [], 'suggestion': '', 'learned': []}
        tokens = {'input': 10, 'cached': 0, 'output': 1}
        self.finish(Job.objects.first(), tokens=tokens, result={**blank, 'action': 'assign', 'department': 'Development'})
        self.assertEqual(self.sent, [])
        self.finish(Job.objects.first(), tokens=tokens, result={**blank, 'action': 'ask', 'question': 'Which?'})
        (_, data), = self.sent
        self.assertEqual((data['body'], data['url']), ('It needs your answer to go on.', Job.objects.first().url + '#decide'))

    def test_the_sound_of_each_project(self):
        self.client.post(reverse('runners:alerts'), {f'tone-{self.project.pk}': 'bell', f'alerts-{self.project.pk}': 'on'})
        self.project.refresh_from_db()
        self.assertEqual((self.project.tone, self.project.alerts), ('bell', True))
        self.client.post(reverse('runners:alerts'), {f'tone-{self.project.pk}': 'loud'})
        self.client.post(reverse('runners:alerts'), {f'tone-{self.project.pk}': 'none'})
        self.project.refresh_from_db()
        self.assertEqual((self.project.tone, self.project.alerts), ('none', False))

    def test_a_browser_that_left_is_forgotten_and_a_fault_is_shown(self):
        self.add()
        device = Device.objects.get()

        class Answer:
            def __init__(self, code):
                self.code = code

            def open(self, request, timeout):
                self.request = request
                raise HTTPError(request.full_url, self.code, '', {}, None)
        with patch.object(alerts, 'build_opener', return_value=(service := Answer(500))):
            self.assertContains(self.client.post(reverse('runners:device-test', args=[device.pk]), follow=True), 'answered 500')
        self.assertEqual((service.request.get_header('Content-encoding'), service.request.get_header('Urgency')), ('aes128gcm', 'high'))
        self.assertContains(self.client.get(reverse('runners:settings') + '?tab=alerts'), 'answered 500')
        with patch.object(alerts, 'build_opener', return_value=Answer(410)):
            self.assertContains(self.client.post(reverse('runners:device-test', args=[device.pk]), follow=True), 'has turned notifications off')
        self.assertFalse(Device.objects.exists())


@isolated_views
class LogoTests(Base):
    """Which account an agent uses, at a glance."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.staff)
        self.account = self.runner.accounts.get(name='personal')
        self.link = reverse('runners:account-logo', args=[self.account.pk])

    def send(self, size=(400, 100), **values):
        out = io.BytesIO()
        Image.new('RGBA', size, (200, 30, 30, 255)).save(out, 'PNG')
        return self.client.post(self.link, {'logo': SimpleUploadedFile('logo.png', out.getvalue()), **values}, follow=True)

    def test_each_provider_has_a_plain_mark_until_the_owner_sends_a_logo(self):
        Agent.objects.create(name='One of Claude', account=self.account)
        Agent.objects.create(name='One of ChatGPT', account=self.runner.accounts.get(name='chat'))
        page = self.client.get(reverse('runners:agents'))
        self.assertContains(page, 'rn-brand-claude')
        self.assertContains(page, 'rn-brand-chatgpt')
        self.assertContains(page, 'Claude · personal')
        self.assertEqual(self.client.get(self.link).status_code, 404)
        self.assertContains(self.send(), 'Logo of the personal account changed.')
        with CaptureQueriesContext(connection) as queries:
            page = self.client.get(reverse('runners:agents'))
        self.assertNotContains(page, 'rn-brand-claude')
        self.assertContains(page, self.link + '?v=')
        self.assertEqual(sum('runners_logo' in row['sql'] for row in queries), 1)
        for address in ('spending', 'settings'):
            for tab in ('', '?tab=accounts', '?tab=subscriptions'):
                self.assertEqual(self.client.get(reverse(f'runners:{address}') + tab).status_code, 200)
        self.client.post(self.link, {'remove': '1'})
        self.assertContains(self.client.get(reverse('runners:agents')), 'rn-brand-claude')

    def test_a_wide_logo_is_kept_whole_on_white(self):
        self.send()
        kept = Image.open(io.BytesIO(self.client.get(self.link).content))
        self.assertEqual((kept.size, kept.format), ((faces.SIDE, faces.SIDE), 'JPEG'))
        self.assertGreater(min(kept.getpixel((96, 5))), 245)
        self.assertGreater(kept.getpixel((2, 96))[0] - kept.getpixel((2, 96))[1], 100)

    def test_only_staff_and_only_pictures(self):
        self.assertContains(self.client.post(self.link, {}, follow=True), 'Choose a picture first.')
        bad = self.client.post(self.link, {'logo': SimpleUploadedFile('logo.svg', b'<svg onload="alert(1)"/>')}, follow=True)
        self.assertContains(bad, 'not a picture this site can read')
        self.assertEqual(Client().get(self.link).status_code, 302)
        self.assertEqual(Client().post(self.link, {'remove': '1'}).status_code, 302)


@isolated_views
class PhotoTests(Base):
    """An agent's photo: what is kept of it, and where it shows."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.staff)
        self.link = reverse('runners:agent-photo', args=[self.agent.pk])

    def picture(self, size=(600, 900), kind='JPEG', mode='RGB', color='#cc3344', **options):
        out = io.BytesIO()
        Image.new(mode, size, color).save(out, kind, **options)
        return out.getvalue()

    def send(self, data, **values):
        return self.client.post(self.link, {'photo': SimpleUploadedFile('me.jpg', data), **values}, follow=True)

    def test_only_a_small_clean_square_is_kept(self):
        exif = Image.Exif()
        exif[0x0112], exif[0x010E] = 6, 'Taken at home'  # On its side, with a description.
        exif.get_ifd(0x8825)[1] = 'N'
        half = Image.new('RGB', (900, 600), 'red')
        half.paste('blue', (0, 0, 450, 600))
        out = io.BytesIO()
        half.save(out, 'JPEG', exif=exif)
        self.assertContains(self.send(out.getvalue()), 'changed')
        page = self.client.get(self.link)
        self.assertEqual(page['Content-Type'], 'image/jpeg')
        kept = Image.open(io.BytesIO(page.content))
        self.assertEqual((kept.format, kept.size, len(kept.getexif())), ('JPEG', (192, 192), 0))
        self.assertNotIn(b'Taken at home', page.content)
        # Turned the right way up: what was on the left is now at the top.
        self.assertGreater(kept.getpixel((96, 10))[2], 200)
        self.assertGreater(kept.getpixel((96, 180))[0], 200)
        self.send(self.picture(kind='PNG', mode='RGBA', color=(0, 0, 0, 0)))
        self.assertEqual(Image.open(io.BytesIO(self.client.get(self.link).content)).getpixel((5, 5)), (255, 255, 255))
        self.assertEqual(Photo.objects.count(), 1)

    def test_other_files_are_refused(self):
        for data, words in ((b'<svg xmlns="http://www.w3.org/2000/svg"/>', 'not a picture'), (self.picture()[:300], 'not a picture'),
                            (self.picture(kind='GIF'), 'not a picture'), (self.picture((9000, 9000), 'PNG', '1', 1), 'too many pixels')):
            self.assertContains(self.send(data), words)
        with patch('runners.faces.MOST_BYTES', 10):
            self.assertContains(self.send(self.picture()), 'too big')
        self.assertContains(self.client.post(self.link, follow=True), 'Choose a picture first')
        self.assertFalse(Photo.objects.exists())
        self.assertEqual(self.client.get(self.link).status_code, 404)

    def test_only_the_owner_sees_or_changes_it(self):
        self.send(self.picture())
        self.assertEqual(Client().get(self.link).status_code, 302)
        self.assertEqual(Client().post(self.link, {'remove': 1}).status_code, 302)
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.staff)
        self.assertEqual(strict.post(self.link, {'remove': 1}).status_code, 403)
        self.assertTrue(Photo.objects.exists())

    def test_it_shows_wherever_the_agent_speaks(self):
        self.send(self.picture())
        image = f'src="{self.link}?v={Photo.objects.get().mark}"'
        job = self.job(kind='ask', agent=self.agent.name, prompt='Why?', state='done', finished=timezone.now(), result={'answer': 'So.'})
        for page in (reverse('runners:agents'), reverse('runners:agent', args=[self.agent.pk]), reverse('runners:job', args=[job.pk]),
                     reverse('dashboard:tasks'), reverse('dashboard:conversations')):
            self.assertContains(self.client.get(page), image)
        # One query brings every photo, however many times they show.
        self.job(kind='ask', agent=self.agent.name, prompt='And?', state='done', finished=timezone.now(), result={'answer': 'So.'})
        with CaptureQueriesContext(connection) as queries:
            self.client.get(reverse('dashboard:tasks'))
        self.assertEqual(sum('runners_photo' in row['sql'] for row in queries), 1)
        self.assertContains(self.client.post(self.link, {'remove': 1}, follow=True), 'removed')
        self.assertNotContains(self.client.get(reverse('runners:agents')), self.link)

    def test_a_name_finds_the_agent_of_its_project_first(self):
        photos = {(1, 'Ana'): 'hers', (None, 'Ana'): 'shared', (None, 'Leo'): 'his'}
        self.assertEqual([faces.find(photos, *who) for who in ((1, 'Ana'), (2, 'Ana'), (2, 'Leo'), (2, 'Eva'))], ['hers', 'shared', 'his', None])

    def test_a_notice_carries_the_photo_of_who_calls(self):
        Device.objects.create(user=self.staff, name='Phone', endpoint='https://fcm.googleapis.com/x', p256dh='a', auth='b')
        self.send(self.picture())
        sent = []
        with patch.object(alerts, '_later', lambda devices, data: sent.append(data['icon'])):
            alerts.tell(self.project, 'Hello', '/', self.agent.name)
            alerts.tell(self.project, 'Hello', '/', 'Someone else')
        self.assertEqual(sent, [f'{self.link}?v={Photo.objects.get().mark}', ''])


class CopyTests(TransactionTestCase):
    """Copies of the database: checked before the oldest ones go."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)
        patcher = override_settings(BACKUP_DIR=self.folder)
        patcher.enable()
        self.addCleanup(patcher.disable)

    def test_a_copy_can_be_read_and_the_oldest_go(self):
        runner = Runner.objects.create(name='casa')
        project = Project.objects.create(runner=runner, key='code/app')
        Trial.objects.create(project=project, commit='a' * 40, command='x', said={'tail': 'said with a real key'}, moved=timezone.now())
        for day in range(1, 5):
            (self.folder / f'office-2026010{day}-000000.sqlite3').write_text('old')
        (self.folder / 'mine.txt').write_text('keep')
        call_command('backup', keep=3, stdout=io.StringIO())
        found = copies.saved()
        self.assertEqual((len(found), found[1].name), (3, 'office-20260104-000000.sqlite3'))
        self.assertTrue((self.folder / 'mine.txt').exists())
        self.assertEqual(found[0].stat().st_mode & 0o777, 0o600)
        self.assertEqual(sqlite3.connect(found[0]).execute('select key from runners_project').fetchall(), [('code/app',)])
        self.assertNotIn(b'said with a real key', found[0].read_bytes())
        self.assertFalse(copies.late(copies.latest()))

    def test_a_failed_copy_removes_nothing(self):
        (self.folder / 'office-20260101-000000.sqlite3').write_text('old')
        with patch.object(copies, '_sqlite', side_effect=copies.CopyError('no room')), self.assertRaisesRegex(CommandError, 'no room'):
            call_command('backup', keep=1)
        self.assertEqual([item.name for item in self.folder.iterdir()], ['office-20260101-000000.sqlite3'])

    def test_the_owner_hears_when_it_stops(self):
        old = self.folder / 'office-20260101-000000.sqlite3'
        old.write_text('old')
        os.utime(old, (0, 0))
        self.assertIn('The daily copy has stopped', [row['title'] for row in Needs().rows])
        old.unlink()
        self.assertEqual(Needs().rows, [])


class SharedCacheTests(TestCase):
    def test_login_limits_live_in_the_database(self):
        cache.set('attempts', 3)
        with connection.cursor() as cursor:
            cursor.execute('SELECT COUNT(*) FROM dch_cache')
            self.assertEqual(cursor.fetchone()[0], 1)
        self.assertTrue(cache.add('code', 1))
        self.assertFalse(caches.create_connection('default').add('code', 1))


try:
    from dch_runner import keys as host_keys, projects, worker
    from dch_runner import setup
    from tests.support import FAKE, FAKE_WORKER, Installation, git, jail_works, repository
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
        session = self.client.session
        session['settings_unlocked_until'] = time.time() + 600
        session.save()

    def round(self):
        worker.run(self.install.load(), once=True)

    def request_card(self):
        project = Project.objects.get()
        self.client.post(reverse('runners:enable', args=[project.pk]))
        agent, _ = Agent.objects.get_or_create(name='Ana', account=Account.objects.get(name='personal'))
        self.client.post(reverse('runners:request', args=[project.pk]), {'kind': 'card', 'agent': agent.pk})
        return Job.objects.first()

    def test_read_the_files_of_a_project(self):
        app = self.install.code / 'app'
        (app / 'shop').mkdir()
        (app / 'shop/price.py').write_text("PRICE = 10\nPASSWORD = '" + 'Xk9' + "vQ2mLr8TzP4w'\n")
        git(app, 'add', '.')
        git(app, 'commit', '-qm', 'Price')
        self.round()
        project = Project.objects.get()
        self.client.post(reverse('runners:enable', args=[project.pk]))
        link = reverse('runners:files', args=[project.pk])
        self.assertContains(self.client.get(link), 'Asking casa')
        self.round()
        self.assertEqual([row['name'] for row in self.client.get(link).context['page']], ['shop', '.gitignore', 'README.md'])
        self.client.get(link, {'at': 'shop/price.py'})
        self.round()
        self.assertEqual(self.client.get(link, {'at': 'shop/price.py'}).context['lines'], ['PRICE = 10', "PASSWORD = '••••••••'"])

    def test_keep_a_key_and_check_with_it(self):
        home = self.install.root / 'mine'
        setup.projects_folder(self.install.file, home)
        repository(home / 'shop')
        self.round()
        project = Project.objects.get(key='mine/shop')
        self.client.post(reverse('runners:enable', args=[project.pk]))
        value = 'real-value-' + 'Zq81LmPx'
        self.assertEqual(Runner.objects.get().seal, '')  # Until its owner makes the password there.
        word, now = host_keys.password(self.install.load()), str(int(time.time()))
        Runner.objects.update(sync_wanted=True)
        self.round()
        self.round()
        half, salt, _ = Runner.objects.get().seal.split('.')
        half, signer, pieces = load_der_public_key(b64decode(half)), host_keys.derive(word, b64decode(salt)), []

        def proof(mark, kind, *fields):
            return f'{now}.{mark * 32}.{host_keys.sign(signer, kind, now, mark * 32, *fields)}'
        for piece in [json.dumps({'hosts': [], 'value': value}).encode()]:
            pieces.append(b64encode(half.encrypt(b'm' * 16 + piece, padding.OAEP(padding.MGF1(hashes.SHA256()), hashes.SHA256(), b'mine/shop\nSHOP_KEY\n1/1'))).decode())
        self.client.post(reverse('runners:key-save', args=[project.pk]), {'name': 'SHOP_KEY', 'test': 'fake', 'sealed': ','.join(pieces), 'proof': proof('a', 'key', 'mine/shop', 'SHOP_KEY', *pieces)})
        self.round()
        project.refresh_from_db()
        self.assertEqual((project.held, Variable.objects.get().sealed, Variable.objects.get().problem), ({'SHOP_KEY': []}, None, ''))
        self.client.post(reverse('runners:key-command', args=[project.pk]), {'command': f'echo "$SHOP_KEY"; test "$SHOP_KEY" = {value[:11]}"Zq81""LmPx"'})
        # Somebody writes in the database of Office. The server does not do it.
        Trial.objects.create(project=project, commit=project.commit, command='echo $SHOP_KEY | rev', proof=proof('b', 'check', 'mine/shop', '', project.commit, 'make pay'), moved=timezone.now())
        self.round()
        self.assertIn('not signed', Trial.objects.get().problem)
        Trial.objects.all().delete()
        project.refresh_from_db()
        self.client.post(reverse('runners:key-check', args=[project.pk]), {'change': '', 'order': keys.order(project), 'proof': proof('c', 'check', 'mine/shop', '', project.commit, project.check_command, 'SHOP_KEY', 'fake')})
        self.round()
        trial = Trial.objects.get()
        self.assertEqual((trial.state, trial.ok, trial.said and trial.said['tail']), ('done', True, '••••••••'), trial.problem)
        self.client.post(reverse('runners:key-remove', args=[project.pk]), {'name': 'SHOP_KEY'})
        self.round()
        project.refresh_from_db()
        self.assertEqual((project.held, Variable.objects.count()), ({}, 0))

    def test_undo_a_change_and_bring_it_back(self):
        home = self.install.root / 'mine'
        setup.projects_folder(self.install.file, home)
        shop = repository(home / 'shop')
        (shop / 'price.txt').write_text('10\n')
        git(shop, 'add', '.')
        git(shop, 'commit', '-qm', 'Raise the price')
        (shop / 'notes.txt').write_text('not saved yet')
        self.round()
        project = Project.objects.get(key='mine/shop')
        self.assertEqual([item.changeable for item in Project.objects.order_by('key')], [False, True])
        self.client.post(reverse('runners:enable', args=[project.pk]))
        for subject, exists in (('Raise the price', False), ('Undo: Raise the price', True)):
            Runner.objects.update(sync_wanted=True)
            self.round()
            self.round()
            row = next(row for row in History.objects.get(project=project).data['commits'] if row['subject'] == subject)
            self.client.post(reverse('runners:undo-look', args=[project.pk, row['id']]), {'kind': 'one'})
            self.round()
            item = Undo.objects.first()
            self.assertEqual((item.state, [file['path'] for file in item.seen['files']]), ('seen', ['price.txt']), item.problem)
            self.client.post(reverse('runners:undo-confirm', args=[item.pk]))
            self.round()
            item.refresh_from_db()
            self.assertEqual((item.state, item.problem, (shop / 'price.txt').exists()), ('done', '', exists))
        self.assertEqual((shop / 'notes.txt').read_text(), 'not saved yet')
        self.assertEqual(subprocess.run(['git', '-C', str(shop), 'log', '--format=%s'], capture_output=True, text=True).stdout.splitlines(),
                         ['Bring back: Raise the price', 'Undo: Raise the price', 'Raise the price', 'uno'])

    def test_a_project_comes_from_github_and_its_changes_go_back(self):
        from tests.fake_github import KEY, GitHub
        hub = GitHub(self.install.root / 'hub')
        self.addCleanup(hub.close)
        there = hub.add('me/shop', repository(self.install.root / 'source'))
        home = self.install.root / 'mine'
        setup.projects_folder(self.install.file, home)
        self.install.file.write_text(self.install.file.read_text() + f'\n[github]\nurl = "{hub.url}"\napi = "{hub.url}/api"\n')
        self.install.write('settings/github-key', KEY + '\n')
        self.round()
        do = lambda view, *args, **data: self.client.post(reverse('runners:' + view, args=args), data, follow=True)
        self.assertContains(do('project-new', kind='github', runner=self.runner.pk, source='me/shop'), 'From GitHub requested')
        self.round()
        self.round()
        project = Project.objects.get(key='mine/shop')
        self.assertEqual((project.enabled, project.changeable, Start.objects.get().state), (True, True, 'done'))
        (home / 'shop/price.txt').write_text('10\n')
        git(home / 'shop', 'add', '-A')
        git(home / 'shop', 'commit', '-qm', 'Raise the price')
        do('send-look', project.pk)
        self.round()
        item = Send.objects.get()
        self.assertEqual((item.state, item.repo, item.branch, [row['path'] for row in item.seen['files']]), ('seen', 'me/shop', 'main', ['price.txt']), item.problem)
        do('send-confirm', item.pk)
        self.round()
        item.refresh_from_db()
        self.assertEqual((item.state, item.problem, item.count), ('done', '', 1))
        subjects = subprocess.run(['git', '-C', str(there), 'log', '--format=%s', 'main'], capture_output=True, text=True).stdout.splitlines()
        self.assertEqual(subjects, ['Raise the price', 'uno'])
        self.assertNotIn(KEY, json.dumps([list(model.objects.values()) for model in (Runner, Send, Start, Change)], default=str))

    def test_an_agent_changes_the_project_and_the_owner_accepts(self):
        """The goal of the whole program: ask, see what was done, accept it and undo it. It corrects its own mistake on the way."""
        self.install.edit(f'program = "{FAKE}"', f'program = "{FAKE_WORKER}"')
        home = self.install.root / 'mine'
        setup.projects_folder(self.install.file, home)
        shop = repository(home / 'shop')
        (shop / 'check.sh').write_text('grep -q 9 price.txt && echo "1 test passed" || { echo "the price is wrong"; exit 1; }\n')
        (shop / 'price.txt').write_text('9\n')
        git(shop, 'add', '-A')
        git(shop, 'commit', '-qm', 'Shop')
        self.round()
        project = Project.objects.get(key='mine/shop')
        do = lambda view, *args, **data: self.client.post(reverse('runners:' + view, args=args), data, follow=True)
        do('enable', project.pk)
        do('set-up', project.pk, account=Account.objects.get().pk)
        do('limits', project.pk, budget='100000', test_command='sh check.sh')
        do('agent-level', Agent.objects.get(post='head').pk, level='works')
        plan = [{'action': 'assign', 'department': 'Development'}, {'write': {'price.txt': '8\n'}, 'title': 'Lower the price'},
                {'write': {'price.txt': '19\n'}, 'answer': 'The price is 19 now.', 'title': 'Change the price'}]
        (self.install.account / 'plan').write_text('\n'.join(map(json.dumps, plan)))
        do('talk', project.pk, prompt='Change the price')
        relay = Relay.objects.get()
        for _ in plan:
            self.round()
        work = Work.objects.get()
        self.assertEqual((work.state, work.title, work.test['ok'], [row['path'] for row in work.files]), ('ready', 'Change the price', True, ['price.txt']), relay.last.detail)
        self.assertIn('the price is wrong', (self.install.account / 'prompts').read_text())
        self.assertEqual((shop / 'price.txt').read_text(), '9\n')
        self.assertContains(do('work-accept', work.pk, commit=work.commit), 'Waiting for the server')
        self.round()
        work.refresh_from_db()
        self.assertEqual((work.state, work.problem, (shop / 'price.txt').read_text()), ('joined', '', '19\n'))
        self.assertContains(self.client.get(reverse('runners:relay', args=[relay.pk])), 'The price is 19 now.')
        # It is in the history, with who made it, and it can be undone.
        self.round()
        row = History.objects.get(project=project).data['commits'][0]
        self.assertEqual((row['id'], row['subject'], row['helpers']), (work.made, 'Change the price', ['Development']))
        do('undo-look', project.pk, row['id'], kind='one')
        self.round()
        do('undo-confirm', Undo.objects.get().pk)
        self.round()
        self.assertEqual((Undo.objects.get().state, (shop / 'price.txt').read_text()), ('done', '9\n'))

    def test_card_from_request_to_acceptance(self):
        self.round()
        job = self.request_card()
        self.round()
        job.refresh_from_db()
        self.assertEqual((job.state, job.error), ('done', ''))
        self.assertEqual(job.result['summary'], 'visible:; lista:si; Proyecto de prueba')
        self.assertEqual([event.text.split(' ')[0] for event in job.events.all()], ['Copy', 'Reads'])
        self.client.post(reverse('runners:review', args=[job.pk]), {'decision': 'accept'})
        self.assertContains(self.client.get(reverse('runners:project', args=[job.project_id]) + '?tab=knowledge'), 'make test')
        self.assertFalse(list((self.install.root / 'state/jobs').glob('*')))

    def test_signed_out_account_is_explained(self):
        self.round()
        job = self.request_card()
        (self.install.account / 'session').write_text('login')
        self.round()
        job.refresh_from_db()
        self.assertEqual((job.state, job.error), ('failed', 'login'))
        self.assertContains(self.client.get(reverse('runners:job', args=[job.pk])), 'The AI account is signed out')

    def test_codex_from_adding_the_account_to_the_answer(self):
        """Everything the owner does here happens in the browser."""
        home = self.install.root / 'home'
        home.mkdir()
        with patch.dict('os.environ', {'HOME': str(home)}):
            runner = worker.Worker(self.install.load())
            runner.step()
            self.client.post(reverse('runners:account-add'), {
                'runner': self.runner.pk, 'name': 'chat', 'provider': 'codex'})
            for _ in range(3):
                runner.step()
            account = Account.objects.get(name='chat')
            self.assertFalse(account.ready)
            self.client.post(reverse('runners:sign-in', args=[account.pk]))
            runner.step()
            runner.signing_in['chat'].join(20)
            runner.step()
            self.client.post(reverse('runners:agent-new'), {
                'name': 'Beto', 'account': account.pk, 'model': 'gpt-test', 'instructions': 'Eres Ana'})
            project = Project.objects.get()
            self.client.post(reverse('runners:enable', args=[project.pk]))
            self.client.post(reverse('runners:request', args=[project.pk]), {
                'kind': 'ask', 'agent': Agent.objects.get(name='Beto').pk, 'prompt': '¿Qué es?'})
            runner.step()
            # It starts with a maximum, so it waits until the program says how much is used.
            self.assertEqual(Job.objects.get().state, 'queued')
            (home / '.config/codex-profiles/chat/used').write_text('3 10\n')
            runner.next_review = runner.next_inventory = 0
            runner.step()
            self.assertEqual([row['used'] for row in Account.objects.get(name='chat').usage], [3, 10])
            runner.step()
            # An answer from an agent that could not run anything is not an answer.
            self.client.post(reverse('runners:request', args=[project.pk]), {
                'kind': 'ask', 'agent': Agent.objects.get(name='Beto').pk, 'prompt': 'sin pieza'})
            runner.step()
        lost = Job.objects.get(prompt='sin pieza')
        self.assertEqual((lost.state, lost.error), ('failed', 'agent'))
        self.assertIn('dch-runner update codex', lost.detail)
        job = Job.objects.exclude(pk=lost.pk).get()
        self.assertEqual((job.state, job.error, job.detail), ('done', '', ''))
        self.assertEqual(job.result['answer'], 'esquema:si persona:si opciones: --model gpt-test')
        self.assertTrue((home / '.config/codex-profiles/chat/auth.json').exists())

    def test_a_question_waits_at_the_maximum_and_then_reports_its_tokens(self):
        self.round()
        job = self.request_card()
        Job.objects.filter(pk=job.pk).update(kind='ask', prompt='x')
        Project.objects.update(card=CARD)
        (self.install.account / 'used').write_text('50 20\n')
        Account.objects.update(max_session=50)
        self.round()  # The server looks again right before starting, although Office did not know yet.
        job.refresh_from_db()
        self.assertEqual((job.state, job.events.count()), ('queued', 0))
        (self.install.account / 'used').write_text('49 20\n')
        self.round()
        job.refresh_from_db()
        self.assertEqual((job.state, job.error, job.tokens, job.tokens_cached, job.used_model),
                         ('failed', 'output', 1315, 5000, 'claude-main'))  # The stand-in only writes summaries.
        self.round()
        self.assertEqual([row['used'] for row in Account.objects.get(name='personal').usage], [49, 20])

    def test_agents_in_turns_with_the_real_program(self):
        self.round()
        project = Project.objects.get()
        self.client.post(reverse('runners:enable', args=[project.pk]))
        (self.install.account / 'answers').write_text('')
        account = Account.objects.get(name='personal')
        turns = {f'step{number}': Agent.objects.create(name=name, account=account).pk for number, name in enumerate(('Ana', 'Eva', 'Leo'), 1)}
        self.client.post(reverse('runners:request', args=[project.pk]), {
            'kind': 'relay', 'prompt': 'Why?', 'max_tokens': '50000', **turns})
        for _ in turns:
            self.round()
        relay = Relay.objects.get()
        self.assertEqual([(job.state, job.error, job.detail) for job in relay.jobs.all()], [('done', '', '')] * 3)
        self.assertEqual([next(iter(job.result.values())) for job in relay.jobs.order_by('step')],
                         ['NOTE ONE earlier:no', 'NOTE ONE earlier:yes', 'final earlier:yes'])
        self.assertEqual((relay.state, relay.used), ('done', (2750, 0)))

    def test_a_project_manager_with_the_real_program(self):
        self.round()
        project = Project.objects.get()
        self.client.post(reverse('runners:enable', args=[project.pk]))
        self.client.post(reverse('runners:set-up', args=[project.pk]), {'account': Account.objects.get(name='personal').pk})
        Project.objects.update(ask_first=True)
        self.client.post(reverse('runners:talk', args=[project.pk]), {'prompt': 'Why?'})
        for _ in range(2):
            self.round()
        relay = Relay.objects.get()
        self.assertEqual([(job.state, job.error, job.detail) for job in relay.jobs.all()], [('done', '', '')] * 2)
        self.assertEqual([(step['agent'], step['task']) for step in relay.plan], [('Explorer', 'Look at README')])
        self.client.post(reverse('runners:relay-continue', args=[relay.pk]))
        for _ in range(2):
            self.round()
        relay = Relay.objects.get()
        # What the specialist learned reached the head without opening the file again.
        self.assertEqual((relay.state, relay.last.result['answer']), ('done', 'final known:yes'))
        self.assertEqual([note.path for note in project.file_notes.all()], ['README.md'])
        self.assertIn('1 files are already known and have not changed.', [event.text for event in relay.last.events.all()])

    def test_a_conversation_with_a_picture_with_the_real_program(self):
        (self.install.account / 'answers').touch()
        self.round()
        project = Project.objects.get()
        self.client.post(reverse('runners:enable', args=[project.pk]))
        agent = Agent.objects.create(name='Ana', account=Account.objects.get(name='personal'))
        out = io.BytesIO()
        Image.new('RGB', (1200, 800), 'navy').save(out, 'PNG')
        self.client.post(reverse('runners:request', args=[project.pk]), {
            'kind': 'ask', 'agent': agent.pk, 'prompt': 'What is wrong here?', 'pictures': SimpleUploadedFile('error.png', out.getvalue(), 'image/png')})
        self.round()
        relay = Relay.objects.get()
        self.assertEqual((relay.state, relay.last.result['answer']), ('done', 'final earlier:no said:no seen: /pictures/1.jpg'))
        self.client.post(reverse('runners:reply', args=[relay.pk]), {'text': 'And now?'})
        self.round()
        relay = Relay.objects.get()
        self.assertEqual((relay.round, relay.last.prompt, relay.last.result['answer']), (1, 'And now?', 'final earlier:no said:yes seen: /pictures/1.jpg'))
        self.assertFalse(list((self.install.root / 'state').rglob('*.jpg')))  # They leave with the work.

    def test_folder_removed_after_the_request(self):
        self.round()
        job = self.request_card()
        self.install.edit(f'path = "{self.install.code}"', f'path = "{self.install.root}/state-x"')
        self.round()
        job.refresh_from_db()
        self.assertEqual((job.state, job.error), ('failed', 'not_allowed'))
        self.assertFalse(Project.objects.get().available)

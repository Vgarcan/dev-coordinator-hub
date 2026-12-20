"""Private lab contract and a real HTTP worker round-trip with a fake Ollama server."""
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import secrets
from threading import Thread
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import Client, LiveServerTestCase, TestCase

from local_llm.ollama import OllamaConfig
from scripts.lab_worker import LabClient, run_once
from .models import AgentMessage, LabEvent, LabJob


class LabSetup:
    def setUp(self):
        super().setUp()
        self.token, self.other, self.readonly = (secrets.token_urlsafe(32) for _ in range(3))
        grants = [
            {'actor': actor, 'sha256': hashlib.sha256(token.encode()).hexdigest(),
             'projects': ['ui'], 'scopes': scopes}
            for actor, token, scopes in [
                ('ollama-lab', self.token, ['jobs:read', 'jobs:write']),
                ('other', self.other, ['jobs:read', 'jobs:write']),
                ('reader', self.readonly, ['jobs:read']),
            ]
        ]
        env = patch.dict('os.environ', {'DCH_LAB_ENABLED': '1', 'DCH_AGENT_GRANTS': json.dumps(grants)})
        env.start()
        self.addCleanup(env.stop)
        self.owner = get_user_model().objects.create_superuser('owner', password=secrets.token_urlsafe(20))
        self.owner_client = Client(HTTP_HOST='localhost')
        self.owner_client.force_login(self.owner)
        self.machine = Client(enforce_csrf_checks=True, HTTP_HOST='localhost')
        self.url = '/api/v1/projects/ui/jobs/'
        self.staff = '/private/integration-lab/'

    def assign(self, **overrides):
        body = {'action': 'assign', 'key': str(uuid4()), 'worker': 'ollama-lab',
                'case': 'case-01', 'provider': 'fixture', 'model': ''} | overrides
        response = self.owner_client.post(self.staff, body)
        self.assertEqual(response.status_code, 302)
        return LabJob.objects.get(pk=body['key'])

    def post(self, path, body, token=None):
        return self.machine.post(self.url + path, body, content_type='application/json',
                                 HTTP_AUTHORIZATION='Bearer ' + (token or self.token))

    def get(self, path='', token=None):
        return self.machine.get(self.url + path,
                                HTTP_AUTHORIZATION='Bearer ' + (token or self.token))


class LabTests(LabSetup, TestCase):
    def test_assignment_claim_review_and_private_reply(self):
        key = str(uuid4())
        job = self.assign(key=key)
        self.assign(key=key)  # double submit produces one record
        self.assertEqual(LabJob.objects.count(), 1)
        self.assertEqual(self.get().json()['jobs'][0]['id'], key)
        self.assertNotIn('expected', self.get().json()['jobs'][0])
        self.assertEqual(self.get(token=self.other).json()['jobs'], [])
        self.assertNotContains(self.machine.get('/'), key)
        self.assertNotContains(self.machine.get('/conversations/'), key)
        claimed = self.post(f'{key}/claim/', {})
        self.assertEqual(claimed.status_code, 200)
        attempt = claimed.json()['attempt']
        self.assertEqual(self.post(f'{key}/claim/', {}).status_code, 409)
        self.assertEqual(self.get().json()['jobs'], [])
        payload = {'attempt': attempt, 'result': 'dependency', 'error': ''}
        self.assertEqual(self.post(f'{key}/complete/', payload, self.other).status_code, 404)
        self.assertEqual(self.post(f'{key}/complete/', {**payload, 'attempt': str(uuid4())}).status_code, 404)
        self.assertEqual(self.post(f'{key}/complete/', payload).status_code, 200)
        self.assertEqual(self.post(f'{key}/complete/', payload).status_code, 200)
        self.assertEqual(self.post(f'{key}/complete/', {**payload, 'result': 'unknown'}).status_code, 409)
        job.refresh_from_db()
        self.assertEqual(job.state, 'review')
        self.assertEqual(AgentMessage.objects.count(), 1)
        self.assertEqual(job.reply.actor, 'ollama-lab')
        self.assertEqual(job.reply.thread, 'THR-001')
        page = self.owner_client.get(self.staff + '?job=' + key)
        self.assertContains(page, 'Accept result')
        self.assertContains(page, 'Matches fixture')
        self.assertEqual(self.owner_client.post(self.staff, {'key': key, 'action': 'accept'}).status_code, 302)
        job.refresh_from_db()
        self.assertEqual(job.state, 'done')
        self.assertEqual(list(job.events.order_by('pk').values_list('action', flat=True)),
                         ['assigned', 'claimed', 'result_received', 'accept'])
        self.assertEqual(self.post(f'{key}/complete/', payload).status_code, 200)
        self.assertEqual(AgentMessage.objects.count(), 1)

    def test_access_and_csrf(self):
        job = self.assign()
        claim = f'{job.pk}/claim/'
        self.assertEqual(self.machine.get(self.staff).status_code, 302)
        user = get_user_model().objects.create_user('staff', is_staff=True)
        client = Client(HTTP_HOST='localhost')
        client.force_login(user)
        self.assertEqual(client.get(self.staff).status_code, 403)
        csrf = Client(enforce_csrf_checks=True, HTTP_HOST='localhost')
        csrf.force_login(self.owner)
        self.assertEqual(csrf.post(self.staff, {'action': 'cancel', 'key': str(job.pk)}).status_code, 403)
        self.assertEqual(self.post(claim, {}, self.readonly).status_code, 403)
        self.assertEqual(self.post(claim, {}, self.other).status_code, 404)
        self.assertEqual(self.machine.get(self.url).status_code, 401)
        self.assertEqual(self.machine.get(self.url, REMOTE_ADDR='192.0.2.1',
                        HTTP_AUTHORIZATION='Bearer ' + self.token).status_code, 403)
        with patch.dict('os.environ', {'DCH_LAB_ENABLED': '0'}):
            self.assertEqual(self.get().status_code, 404)
            self.assertEqual(self.owner_client.get(self.staff).status_code, 404)
        with patch.dict('os.environ', {'DCH_AGENT_GRANTS': ''}):
            self.assertEqual(self.get().status_code, 404)
        self.assertEqual(self.post(claim, {'arbitrary_prompt': 'not permitted'}).status_code, 400)
        self.assertEqual(LabEvent.objects.count(), 1)

    def test_failure_mismatch_cancel_and_serial_claim(self):
        first, second = self.assign(), self.assign()
        a = self.post(f'{first.pk}/claim/', {}).json()['attempt']
        self.assertEqual(self.post(f'{second.pk}/claim/', {}).status_code, 409)
        self.assertEqual(self.post(f'{first.pk}/complete/', {
            'attempt': a, 'result': '', 'error': 'provider_unavailable',
        }).json()['state'], 'failed')
        b = self.post(f'{second.pk}/claim/', {}).json()['attempt']
        self.assertEqual(self.post(f'{second.pk}/complete/', {
            'attempt': b, 'result': 'unknown', 'error': '',
        }).json()['state'], 'review')
        self.assertEqual(self.owner_client.post(self.staff, {'key': str(second.pk), 'action': 'accept'}).status_code, 400)
        self.assertEqual(self.owner_client.post(self.staff, {'key': str(second.pk), 'action': 'reject'}).status_code, 302)
        third = self.assign()
        c = self.post(f'{third.pk}/claim/', {}).json()['attempt']
        self.assertEqual(self.owner_client.post(self.staff, {'key': str(third.pk), 'action': 'cancel'}).status_code, 302)
        self.assertEqual(self.post(f'{third.pk}/complete/', {'attempt': c, 'result': 'dependency', 'error': ''}).status_code, 409)
        self.assertEqual(AgentMessage.objects.count(), 2)


class FakeOllama(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_json(self, payload):
        data = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == '/api/tags':
            self.send_json({'models': [{'name': 'test-local:1'}]})
        else:
            self.send_error(404)

    def do_POST(self):
        if self.path != '/api/generate':
            self.send_error(404)
            return
        data = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.calls.append(data)
        self.send_json({'done': True, 'response': 'dependency'})


class LabHTTPTests(LabSetup, LiveServerTestCase):
    host = '127.0.0.1'

    def test_worker_http_ollama_adapter_and_simulation(self):
        server = ThreadingHTTPServer(('127.0.0.1', 0), FakeOllama)
        server.calls = []
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        job = self.assign(provider='ollama', model='test-local:1')
        client = LabClient(self.live_server_url, self.token)
        config = OllamaConfig(True, f'http://127.0.0.1:{server.server_port}', 'test-local:1')
        self.assertIsNone(run_once(client, simulate=True, emit=lambda _: None))
        result = run_once(client, config=config, emit=lambda _: None)
        self.assertEqual(result['state'], 'review')
        self.assertEqual(result['id'], str(job.pk))
        self.assertEqual(len(server.calls), 1)
        self.assertEqual(server.calls[0]['prompt'], job.diagnostic)
        self.assertFalse(server.calls[0]['stream'])
        self.assertIsNone(run_once(client, config=config, emit=lambda _: None))
        self.assertEqual(len(server.calls), 1)
        simulated = self.assign()
        result = run_once(client, simulate=True, emit=lambda _: None)
        self.assertEqual(result['provider'], 'fixture')
        self.assertEqual(result['id'], str(simulated.pk))
        self.assertEqual(len(server.calls), 1)
        self.assertEqual(AgentMessage.objects.count(), 2)

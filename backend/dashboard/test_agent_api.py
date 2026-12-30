"""Exercise the machine interface with disposable, per-test credentials."""
import hashlib
import json
import secrets
from unittest.mock import patch
from uuid import uuid4

from config.view_tests import demo_workspace, isolated_views
from django.test import Client, TestCase

from .models import AgentMessage


@demo_workspace
@isolated_views
class AgentApiTests(TestCase):
    base = '/api/v1/projects/ui/'
    url = base + 'threads/THR-001/messages/'

    def setUp(self):
        self.writer = secrets.token_urlsafe(32)
        self.reader = secrets.token_urlsafe(32)
        grants = [
            {'actor': actor, 'sha256': hashlib.sha256(key.encode()).hexdigest(),
             'projects': ['ui'], 'scopes': scopes}
            for actor, key, scopes in [
                ('writer', self.writer, ['messages:write']),
                ('reader', self.reader, ['context:read', 'messages:read']),
            ]
        ]
        env = patch.dict('os.environ', {'DCH_AGENT_GRANTS': json.dumps(grants)})
        env.start()
        self.addCleanup(env.stop)
        self.client = Client(enforce_csrf_checks=True, HTTP_HOST='localhost')
        self.body = {'message_id': str(uuid4()), 'text': 'Keyboard check pending.'}

    def get(self, path):
        return self.client.get(path, HTTP_AUTHORIZATION='Bearer ' + self.reader)

    def send(self, body, token=None):
        return self.client.post(self.url, body, content_type='application/json',
                                HTTP_AUTHORIZATION='Bearer ' + (token or self.writer))

    def test_default_off_and_missing_authentication(self):
        with patch.dict('os.environ', {'DCH_AGENT_GRANTS': ''}):
            self.assertEqual(self.get(self.base).status_code, 404)
        self.assertEqual(self.client.get(self.base).status_code, 401)
        self.assertEqual(self.send(self.body, secrets.token_urlsafe(32)).status_code, 401)
        self.assertFalse(AgentMessage.objects.exists())

    def test_project_scope_and_roles(self):
        resp = self.get(self.base)
        self.assertEqual(resp.status_code, 200)
        self.assertIn('no-store', resp['Cache-Control'])
        self.assertEqual(resp.json()['project']['id'], 'ui')
        timeline = resp.json()['timeline']
        self.assertEqual(timeline['backlog'], 1)
        self.assertEqual([row['id'] for row in timeline['sprints']], ['SP-12', 'SP-13'])
        self.assertEqual(timeline['sprints'][0]['status'], 'Needs attention')
        self.assertEqual(timeline['sprints'][0]['duration'], 12)
        self.assertNotContains(resp, 'DEMO-005')
        self.assertEqual(self.get('/api/v1/projects/docs/').status_code, 403)
        self.assertEqual(self.get(self.url.replace('THR-001','THR-002')).status_code, 404)
        self.assertEqual(self.send(self.body, self.reader).status_code, 403)
        self.assertEqual(self.client.get(self.url, HTTP_AUTHORIZATION='Bearer ' + self.writer).status_code, 403)
        self.assertEqual(self.client.delete(self.url).status_code, 405)

    def test_transport(self):
        self.assertEqual(self.client.get(self.base, REMOTE_ADDR='192.0.2.1',
            HTTP_AUTHORIZATION='Bearer ' + self.reader).status_code, 403)

        self.assertEqual(self.client.get(self.base, HTTP_X_FORWARDED_FOR='192.0.2.1',
            HTTP_AUTHORIZATION='Bearer ' + self.reader).status_code, 403)
        self.assertEqual(self.client.get(self.base, secure=True, REMOTE_ADDR='192.0.2.1',
            HTTP_AUTHORIZATION='Bearer ' + self.reader).status_code, 200)

    def test_delivery_actor_pagination_and_no_public_leak(self):
        self.assertEqual(self.send(self.body).status_code, 201)
        self.assertEqual(self.send(self.body).status_code, 200)
        self.assertEqual(self.send({**self.body, 'text': 'different'}).status_code, 409)
        rows = self.get(self.url).json()['messages']
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['actor'], 'writer')
        self.assertEqual(rows[0]['text'], self.body['text'])
        self.assertEqual(self.get(self.url + '?after=' + str(rows[0]['id'])).json()['messages'], [])
        self.assertEqual(self.get(self.url + '?after=-1').status_code, 400)
        for path in ('/', '/conversations/'):
            self.assertEqual(self.get(path).status_code, 302)  # An agent key opens no screen.
        self.assertNotContains(self.get(self.base), self.body['text'])

    def test_invalid_payloads(self):
        for changes in ({'text': ' '}, {'actor': 'owner'}, {'message_id': 'bad'}, {'text': 'x' * 2001}):
            self.assertEqual(self.send({**self.body, **changes}).status_code, 400)
        self.assertFalse(AgentMessage.objects.exists())

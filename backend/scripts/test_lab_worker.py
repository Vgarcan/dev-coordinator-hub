"""Offline checks for secret provisioning and the bounded worker contract."""
import hashlib
import json
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock
from uuid import uuid4

from local_llm.lab_contract import CASES, KIND, PROJECT, STORY, TASK, THREAD
from scripts.lab_credentials import provision
from scripts.lab_worker import LabClient, WorkerError, run_once


class LabWorkerTests(unittest.TestCase):
    def test_credentials_separate_and_no_overwrite(self):
        with TemporaryDirectory() as directory:
            server, worker = provision(Path(directory))
            token = worker.read_text().split('DCH_LAB_TOKEN=')[1].strip()
            grants = json.loads(server.read_text().split("'")[1])
            self.assertEqual(grants[0]['sha256'], hashlib.sha256(token.encode()).hexdigest())
            self.assertNotIn(token, server.read_text())
            self.assertEqual(worker.stat().st_mode & 0o777, 0o600)
            self.assertEqual(server.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError):
                provision(Path(directory))
            self.assertIn(token, worker.read_text())

    def test_client_rejects_non_loopback_and_bad_token(self):
        token = secrets.token_urlsafe(32)
        for origin in ('https://127.0.0.1:8000', 'http://example.test:8000',
                       'http://127.0.0.1:8000/path', 'http://localhost:8000',
                       'http://192.0.2.1:8000', 'http://127.0.0.1:99999'):
            with self.subTest(origin=origin), self.assertRaises(WorkerError):
                LabClient(origin, token)
        with self.assertRaises(WorkerError):
            LabClient('http://127.0.0.1:8000', 'invalid')

    def test_untrusted_assignment_never_claimed(self):
        client = Mock()
        job = dict(id=str(uuid4()), kind=KIND, project=PROJECT, story=STORY, task=TASK,
                   thread=THREAD, case='case-01', diagnostic='not the fixture', worker='agent',
                   provider='fixture', model='fixture-v1', state='queued')
        client.request.return_value = {'jobs': [job]}
        with self.assertRaises(WorkerError):
            run_once(client, simulate=True)
        client.request.assert_called_once_with()

    def test_claim_receipt_loss_never_retries_or_executes(self):
        client = Mock()
        job = dict(id=str(uuid4()), kind=KIND, project=PROJECT, story=STORY, task=TASK,
                   thread=THREAD, case='case-01', diagnostic=CASES['case-01'][0], worker='agent',
                   provider='fixture', model='fixture-v1', state='queued')
        client.request.side_effect = [{'jobs': [job]}, WorkerError('unavailable')]
        with self.assertRaises(WorkerError):
            run_once(client, simulate=True)
        self.assertEqual(client.request.call_count, 2)

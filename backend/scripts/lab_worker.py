"""One-shot reference worker for the Integration Lab (standard library only)."""
import argparse
import json
import os
import re
import sys
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener
from uuid import UUID

from local_llm.lab_contract import CASES, KIND, PROJECT, STORY, TASK, THREAD
from local_llm.ollama import LABELS, NoRedirect, OllamaClient, OllamaConfig, OllamaError


class WorkerError(Exception):
    """Redacted failure; do not print server responses or credentials."""


class LabClient:
    def __init__(self, origin, token):
        try:
            url = urlsplit(origin)
            valid = (url.scheme == 'http' and url.hostname == '127.0.0.1'
                     and url.port and not url.username and not url.password
                     and url.path in ('', '/') and not url.query and not url.fragment)
        except ValueError:
            valid = False
        if not valid:
            raise WorkerError('DCH origin must be http://127.0.0.1:PORT (same VM).')
        if not re.fullmatch(r'[A-Za-z0-9_-]{43,128}', token or ''):
            raise WorkerError('A configured worker token is required.')
        self.base = f'http://127.0.0.1:{url.port}/api/v1/projects/{PROJECT}/jobs/'
        self.token = token
        self.opener = build_opener(ProxyHandler({}), NoRedirect())

    def request(self, suffix='', body=None):
        data = None if body is None else json.dumps(body).encode()
        request = Request(self.base + suffix, data=data, headers={
            'Authorization': 'Bearer ' + self.token,
            'Content-Type': 'application/json',
            'Accept': 'application/json',
        }, method='GET' if data is None else 'POST')
        try:
            with self.opener.open(request, timeout=15) as response:
                raw = response.read(128 * 1024 + 1)
            if len(raw) > 128 * 1024:
                raise ValueError
            result = json.loads(raw)
            if not isinstance(result, dict):
                raise ValueError
            return result
        except (OSError, ValueError, RecursionError) as exc:
            raise WorkerError('DCH request failed; inspect the assignment before retrying.') from exc


def validate(job, provider, model):
    """Only exact, checked-in synthetic inputs can reach the local inference API."""
    try:
        job_id = str(UUID(job['id']))
        valid = (
            job['kind'] == KIND and job['project'] == PROJECT and job['story'] == STORY
            and job['task'] == TASK and job['thread'] == THREAD
            and job['provider'] == provider and job['model'] == model
            and job['diagnostic'] == CASES[job['case']][0]
        )
        if not valid:
            raise ValueError
        return job_id
    except (KeyError, ValueError, TypeError, AttributeError) as exc:
        raise WorkerError('Assignment is outside the configured synthetic contract.') from exc


def run_once(client, *, simulate=False, config=None, emit=print):
    """Pull and claim one job; no implicit provider fallback or inference retry."""
    if simulate:
        provider, model = 'fixture', 'fixture-v1'
    else:
        if not config or not config.enabled or not config.model:
            raise WorkerError('Explicitly enable and select a local Ollama model.')
        provider, model = 'ollama', config.model
    jobs = client.request().get('jobs')
    if not isinstance(jobs, list) or not all(isinstance(job, dict) for job in jobs):
        raise WorkerError('Invalid queue response.')
    # The mode and exact local model are fixed before claim. Other jobs remain queued.
    ready = next((job for job in jobs if job.get('provider') == provider and job.get('model') == model), None)
    if ready is None:
        emit('No queued assignment matches this worker mode/model.')
        return None
    key = validate(ready, provider, model)
    claimed = client.request(f'{key}/claim/', {})
    try:
        attempt = str(UUID(claimed['attempt']))
    except (KeyError, ValueError, TypeError, AttributeError) as exc:
        raise WorkerError(f'Claim response unclear for {key}; reconcile manually.') from exc
    result, error = '', ''
    try:
        if (validate(claimed, provider, model) != key or claimed.get('state') != 'running'
                or any(claimed.get(field) != ready.get(field) for field in ('case', 'diagnostic', 'worker'))):
            raise WorkerError('Claim mismatch.')
        if simulate:
            # Explicit deterministic simulation, never represented as model inference.
            result = CASES[claimed['case']][1]
        else:
            result = OllamaClient(config).classify_diagnostic(claimed['diagnostic'])
        if result not in LABELS:
            raise OllamaError('Invalid label')
    except WorkerError:
        result, error = '', 'invalid_assignment'
    except OllamaError:
        result, error = '', 'provider_unavailable'
    try:
        finished = client.request(f'{key}/complete/', {
            'attempt': attempt, 'result': result, 'error': error,
        })
    except WorkerError as exc:
        raise WorkerError(f'Completion uncertain for {key}; inspect DCH, do not rerun inference.') from exc
    if (finished.get('id') != key or finished.get('attempt') != attempt
            or finished.get('result') != result or finished.get('error') != error
            or finished.get('state') not in ('review', 'failed', 'done', 'rejected')):
        raise WorkerError(f'Unexpected completion receipt for {key}; inspect DCH.')
    emit(f'{key}: {provider} / {model} → {finished["state"]} ({result or error})')
    return finished


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--once', action='store_true', required=True, help='Claim at most one assignment')
    parser.add_argument('--simulate', action='store_true', help='Use a fixture; no inference')
    args = parser.parse_args()
    if hasattr(os, 'geteuid') and os.geteuid() == 0:
        parser.error('Run the worker as an unprivileged user, not root.')
    try:
        client = LabClient(os.environ.get('DCH_LAB_URL', 'http://127.0.0.1:8000'),
                           os.environ.get('DCH_LAB_TOKEN', ''))
        config = None if args.simulate else OllamaConfig.from_env()
        finished = run_once(client, simulate=args.simulate, config=config)
        return 2 if finished and finished['state'] == 'failed' else 0
    except (WorkerError, OllamaError) as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())

"""Outbound-only protocol for runners.

A runner calls these routes with its own token. The administrator gate skips this
namespace, so every view here must be wrapped in ``runner_view``.
"""
from base64 import b64decode, b64encode
import hashlib
import json
import re
import secrets
from datetime import datetime, timedelta, timezone as zones
from functools import partial, wraps

from django.core.cache import cache
from django.db import transaction
from django.http import JsonResponse
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from . import alerts, budgets, desk, files, keys, notebook, pictures, prices, relays, undo as going_back, works
from .cards import brief, clean_answer, clean_card, clean_note
from .faces import PhotoError
from .models import CODE_LIFETIME, WINDOWS, Account, History, Job, JobEvent, Picture, Project, Provider, Reading, Relay, Runner, Send, Start, Trial, Undo, Variable, Work
from .relays import notes_for, turn

MAX_BODY = 512 * 1024
MAX_PICTURE = 2_200_000
MAX_PROJECTS = 500
SEEN_EVERY = timedelta(seconds=30)  # Runners call every few seconds. Avoid a write each time.


PAIRING = 'runner-pairing'  # Set while the owner has the pairing window open.
PAIRING_SECONDS = 900
PAIRING_MAX = 20
ALPHABET = 'ABCDEFGHJKMNPQRSTUVWXYZ23456789'  # Without letters and digits that look alike.
# Only the provider's own page may be offered as a sign-in link.
LINKS = {'codex': re.compile(r'https://auth\.openai\.com/[A-Za-z0-9/_-]{1,80}')}


class BadRequest(Exception):
    pass


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def runner_view(view, most=MAX_BODY):
    @csrf_exempt
    @wraps(view)
    def wrapped(request, **kwargs):
        scheme, _, token = request.headers.get('Authorization', '').partition(' ')
        runner = None
        if scheme == 'Bearer' and 32 <= len(token) <= 128:
            runner = Runner.objects.filter(token_sha256=digest(token)).first()
        if not runner:
            return JsonResponse({'error': 'Unknown runner'}, status=401)
        if request.method != 'POST':
            return JsonResponse({'error': 'Use POST'}, status=405)
        try:
            if len(request.body) > most:
                raise BadRequest('Too large')
            body = json.loads(request.body)
            if not isinstance(body, dict):
                raise BadRequest('Expected an object')
            now = timezone.now()
            if not runner.last_seen or now - runner.last_seen > SEEN_EVERY:
                Runner.objects.filter(pk=runner.pk).update(last_seen=now)
            return view(runner, body, **kwargs)
        except (BadRequest, ValueError) as error:
            return JsonResponse({'error': str(error)[:200]}, status=400)
    wrapped.runner_only = True
    return wrapped


def text(row, name, limit, required=True):
    value = row.get(name, '') if isinstance(row, dict) else None
    if (not isinstance(value, str) or len(value) > limit or not value.isprintable()
            or (required and not value.strip())):
        raise BadRequest(f'Invalid {name}')
    return value


def rows(body, name, limit):
    value = body.get(name)
    if not isinstance(value, list) or len(value) > limit:
        raise BadRequest(f'Invalid {name}')
    return value


@csrf_exempt
def pair(request):
    """Take a new runner's token digest and answer with the code its owner must type here.

    It needs no token, so it only answers while the owner has opened the window in Settings.
    """
    if request.method != 'POST':
        return JsonResponse({'error': 'Use POST'}, status=405)
    window = cache.get(PAIRING)
    if not window:
        return JsonResponse({'error': 'Pairing is closed'}, status=403)
    _, _, token = request.headers.get('Authorization', '').partition(' ')
    try:
        if len(request.body) > 1000:
            raise BadRequest('Too large')
        body = json.loads(request.body)
        name = text(body, 'name', 40)
        if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]*', name) or not re.fullmatch(r'[\w-]{32,128}', token, re.A):
            raise BadRequest('Invalid name or token')
    except (BadRequest, ValueError) as error:
        return JsonResponse({'error': str(error)[:200]}, status=400)
    if Runner.objects.filter(name=name, token_sha256__isnull=False).exists():
        return JsonResponse({'error': 'Name in use'}, status=409)
    if not any(cache.add(f'{PAIRING}:{window}:{slot}', 1, PAIRING_SECONDS) for slot in range(PAIRING_MAX)):
        return JsonResponse({'error': 'Too many attempts'}, status=403)
    code = ''.join(secrets.choice(ALPHABET) for _ in range(8))
    cache.set(f'{PAIRING}:{code}', {'name': name, 'token_sha256': digest(token)}, PAIRING_SECONDS)
    return JsonResponse({'code': f'{code[:4]}-{code[4:]}'})


pair.runner_only = True  # The administrator gate must let it answer. The window above is its lock.


def office_accounts(runner):
    """Accounts created here. The runner decides where they live and which program they use."""
    return [{'name': item.name, 'provider': item.provider}
            for item in runner.accounts.all() if not item.in_file]


@runner_view
def hello(runner, body):
    """Let an installation check its address, its token and the accounts it should know."""
    return JsonResponse({'runner': runner.name, 'accounts': office_accounts(runner)})


def number(row, name, top):
    value = row.get(name)
    if type(value) is not int or not 0 <= value <= top:
        raise BadRequest(f'Invalid {name}')
    return value


def read_usage(row):
    """What an account's program said about its plan. Accounts that never say it have no such field."""
    if 'usage' not in row:
        return {'usage': None, 'usage_at': None}
    data = row['usage']
    if not isinstance(data, dict):
        raise BadRequest('Invalid usage')
    at = min(datetime.fromtimestamp(number(data, 'at', 2**33), zones.utc), timezone.now())
    if data.get('windows') is None:
        return {'usage': None, 'usage_at': at}
    found = []
    for item in rows(data, 'windows', len(WINDOWS)):
        if text(item, 'kind', 10) not in WINDOWS or item['kind'] in [seen['kind'] for seen in found]:
            raise BadRequest('Invalid kind')
        found.append({'kind': item['kind'], 'used': number(item, 'used', 100),
                      'resets': None if item.get('resets') is None else number(item, 'resets', 2**33)})
    return {'usage': found or None, 'usage_at': at}


def read_tokens(body):
    """The tokens a run used, when its program said so."""
    data = body.get('tokens')
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise BadRequest('Invalid tokens')
    return {'tokens_in': number(data, 'input', 10**12), 'tokens_cached': number(data, 'cached', 10**12),
            'tokens_out': number(data, 'output', 10**12), 'used_model': text(data, 'model', 80, required=False)}


def read_plan(body):
    """How much of the plan was used before and after the work, by counter. It lets the site work out what a model takes from it."""
    data = body.get('plan')
    if data is None:
        return None
    if not isinstance(data, dict) or not set(data) <= set(WINDOWS):
        raise BadRequest('Invalid plan')
    found = {}
    for kind, pair in data.items():
        if not isinstance(pair, list) or len(pair) != 2 or any(type(value) is not int or not 0 <= value <= 100 for value in pair) or pair[1] < pair[0]:
            raise BadRequest('Invalid plan')
        found[kind] = pair
    return found or None


def read_cost(job, body, tokens):
    """The model that worked and what it cost at public prices: what its program says, or what the table gives."""
    if not tokens:
        return {}
    model = tokens['used_model'] or job.model or Account.objects.filter(
        runner=job.project.runner_id, name=job.account).values_list('model', flat=True).first() or ''
    said = number(body['tokens'], 'cost', 10**12) if 'cost' in body['tokens'] else 0
    return {'used_model': model, 'cost': said or prices.cost(model, tokens['tokens_in'], tokens['tokens_cached'], tokens['tokens_out'])}


def read_places(body):
    """The folder where this server may start projects, and the ones it could link. Only names."""
    data = body.get('places')
    if data is None:
        return None
    if not isinstance(data, dict):
        raise BadRequest('Invalid places')
    return {'folder': text(data, 'folder', 40), 'existing': [text({'name': item}, 'name', 200) for item in rows(data, 'existing', 200)]}


def read_held(row):
    """The names of the real keys that the server has for a project, and where each one may go."""
    found = keys.hosts(row.get('held', {}))
    if found is None:
        raise BadRequest('Invalid held')
    return found


def read_seal(body):
    """What closes a key for this server, and the proof that it is its own. It is public: with it nobody can open or sign anything."""
    if not re.fullmatch(r'(?:[A-Za-z0-9+/]{1,1100}={0,2}\.[A-Za-z0-9+/]{16,40}={0,2}\.[A-Za-z0-9+/]{43}=)?', text(body, 'seal', 1200, required=False)):
        raise BadRequest('Invalid seal')
    return body.get('seal', '')


REPO = re.compile(r'[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}')


def repo_of(row, name):
    if not REPO.fullmatch(text(row, name, 140)):
        raise BadRequest(f'Invalid {name}')
    return row[name]


def read_github(body):
    """The repositories that the key of this server shows. The key stays there."""
    data = body.get('github')
    if data is None:
        return None
    if not isinstance(data, dict) or not re.fullmatch(r'(\d{4}-\d{2}-\d{2})?', text(data, 'ends', 10, required=False)):
        raise BadRequest('Invalid github')
    return {'repos': [{'name': repo_of(row, 'name'), 'private': row.get('private') is True} for row in rows(data, 'repos', 300)],
            'ends': data.get('ends', ''), 'problem': text(data, 'problem', 300, required=False)}


def finish_starts(runner, found):
    """A project the owner asked for has appeared. They typed their code to ask for it, so it starts enabled."""
    for item in runner.starts.filter(state=Start.State.SENT):
        project = found.get(item.key)
        if project:
            Project.objects.filter(pk=project.pk).update(enabled=True)
            Start.objects.filter(pk=item.pk).update(state=Start.State.DONE, project=project)


def sync_accounts(runner, reported):
    known = {item.name: item for item in runner.accounts.all()}
    for name, values in reported.items():
        item = known.pop(name, None)
        if not item:
            if values['in_file']:
                Account.objects.create(runner=runner, name=name, **values)
            continue  # An account deleted here while the runner still remembered it.
        if any(getattr(item, key) != value for key, value in values.items()):
            Account.objects.filter(pk=item.pk).update(**values)
    # What the runner no longer reports cannot be used until it does again.
    Account.objects.filter(pk__in=[item.pk for item in known.values() if item.ready]).update(ready=False)


@runner_view
def sync(runner, body):
    """Replace the runner's inventory. Projects it stops offering stay as history."""
    accounts = {text(row, 'name', 40): {
        'provider': text(row, 'provider', 20), 'ready': row.get('ready') is True,
        'in_file': row.get('in_file') is not False, **read_usage(row),
    } for row in rows(body, 'accounts', 50)}
    if any(row['provider'] not in Provider.values for row in accounts.values()):
        raise BadRequest('Unknown provider')
    going_back.settle()
    works.settle()
    projects = {text(row, 'key', 200): {
        'branch': text(row, 'branch', 200, required=False),
        'commit': text(row, 'commit', 64, required=False),
        'dirty': row.get('dirty') is True, 'changeable': row.get('changeable') is True, 'available': True, 'held': read_held(row),
    } for row in rows(body, 'projects', MAX_PROJECTS)}
    minutes = body.get('max_minutes', 15)
    if type(minutes) is not int or not 1 <= minutes <= 240:
        raise BadRequest('Invalid max_minutes')
    state = {
        'version': text(body, 'version', 20), 'max_minutes': minutes, 'sync_wanted': False, 'places': read_places(body), 'github': read_github(body), 'seal': read_seal(body),
        'providers': [{
            'name': text(row, 'name', 20), 'version': text(row, 'version', 40, required=False),
            'models': [text({'model': item}, 'model', 80) for item in rows(row, 'models', 40)],
            'sign_in': row.get('sign_in') is True, 'own': row.get('own') is True,
            **{name: text(row, name, 40, required=False) for name in ('latest', 'previous')},
        } for row in rows(body, 'providers', 10)] if 'providers' in body else [],
        'checks': [{'name': text(row, 'name', 120), 'problem': text(row, 'problem', 300, required=False)}
                   for row in rows(body, 'checks', 200)] if 'checks' in body else [],
    }
    if runner.back and any(row['name'] == runner.back['name'] and row['version'] == runner.back['to'] for row in state['providers']):
        state['back'] = None  # It is already there, even if its answer was lost.
    with transaction.atomic():
        if any(getattr(runner, name) != value for name, value in state.items()):
            Runner.objects.filter(pk=runner.pk).update(**state)
            runner.places = state['places']
        sync_accounts(runner, accounts)
        known = {item.key: item for item in runner.projects.all()}
        runner.projects.filter(available=True).exclude(key__in=projects).update(available=False)
        for key, values in projects.items():
            item = known.get(key) or Project(runner=runner, key=key)
            if item.pk and all(getattr(item, name) == value for name, value in values.items()):
                continue
            for name, value in values.items():
                setattr(item, name, value)
            item.save()
            known[key] = item
        finish_starts(runner, {key: known[key] for key in projects})
    files.settle()
    return JsonResponse({'ok': True, 'accounts': office_accounts(runner), 'history': {
        key: mark or '' for key, mark in runner.projects.filter(available=True, enabled=True).values_list('key', 'history__mark')}})


@runner_view
def history(runner, body):
    """Keep the branches and changes of one enabled project. The runner sends them only when they change."""
    project = runner.projects.filter(key=text(body, 'project', 200), available=True, enabled=True).first()
    if not project:
        raise BadRequest('Unknown project')
    data = body.get('history')
    if not isinstance(data, dict):
        raise BadRequest('Invalid history')

    def commit(row, name='commit', required=True):
        value = text(row, name, 64, required)
        if value and not re.fullmatch(r'[0-9a-f]{40,64}', value):
            raise BadRequest(f'Invalid {name}')
        return value
    clean = {
        'branch': text(data, 'branch', 200, required=False), 'base': text(data, 'base', 200, required=False),
        'base_commit': commit(data, 'base_commit', required=False), 'remote': text(data, 'remote', 40, required=False),
        'changed': number(data, 'changed', 1_000_000), 'more': data.get('more') is True,
        'branches': [{'name': text(row, 'name', 200), 'commit': commit(row), 'here': row.get('here') is True,
                      'inside': text(row, 'inside', 200, required=False),
                      **{name: number(row, name, 1_000_000) for name in ('ahead', 'behind', 'unsent')}} for row in rows(data, 'branches', 60)],
        'commits': [{'id': commit(row, 'id'), 'parents': [commit({'parent': item}, 'parent') for item in rows(row, 'parents', 8)],
                     'time': number(row, 'time', 2**33), 'author': text(row, 'author', 80, required=False),
                     'helpers': [text({'helper': item}, 'helper', 60) for item in rows(row, 'helpers', 3)],
                     'subject': text(row, 'subject', 200, required=False), 'unsent': row.get('unsent') is True} for row in rows(data, 'commits', 120)]}
    History.objects.update_or_create(project=project, defaults={'mark': text(body, 'mark', 64), 'data': clean, 'seen': timezone.now()})
    return JsonResponse({'ok': True})


def wanted_sign_in(runner):
    """Hand over one requested sign-in, once, and only when the runner already knows the account."""
    if runner.sync_wanted:
        return None
    fresh = timezone.now() - CODE_LIFETIME
    item = runner.accounts.filter(sign_in=Account.SignIn.REQUESTED, sign_in_at__gt=fresh).first()
    if item and Account.objects.filter(pk=item.pk, sign_in=Account.SignIn.REQUESTED).update(
            sign_in=Account.SignIn.STARTED):
        return item.name
    return None


def wanted_start(runner):
    """Hand over one requested project, once."""
    item = runner.starts.filter(state=Start.State.REQUESTED).order_by('created').first() if runner.places else None
    if item and Start.objects.filter(pk=item.pk, state=Start.State.REQUESTED).update(state=Start.State.SENT):
        return {'id': item.pk, 'kind': item.kind, 'name': item.name, 'about': item.about, 'source': item.source}
    return None


def wanted_back(runner):
    """Hand over the version of a program to go back to. It names one the server said it has, so asking twice is harmless."""
    asked = runner.back
    return {'name': asked['name'], 'to': asked['to']} if asked and not asked.get('problem') else None


def errands(runner):
    """What the server does beside any job."""
    return {'sign_in': wanted_sign_in(runner), 'folder': wanted_start(runner), 'back': wanted_back(runner), 'undo': going_back.wanted(runner), 'join': works.wanted(runner),
            'send': going_back.wanted(runner, Send), 'read': files.wanted(runner), 'key': keys.wanted(runner), 'check': keys.to_check(runner), 'soon': files.busy(runner)}


@runner_view
def programs(runner, body):
    """Whether going back to the earlier copy of a program worked."""
    name, version, problem = text(body, 'name', 20), text(body, 'to', 40), text(body, 'error', 200, required=False)
    if runner.back and (runner.back['name'], runner.back['to']) == (name, version):
        Runner.objects.filter(pk=runner.pk).update(back={**runner.back, 'problem': problem} if problem else None)
    return JsonResponse({'ok': True})


def lines(row, name, limit):
    """Text with several lines, such as the difference in a file."""
    value = row.get(name)
    if not isinstance(value, str) or len(value) > limit or not all(char in '\n\t' or char.isprintable() for char in value):
        raise BadRequest(f'Invalid {name}')
    return value


@partial(runner_view, most=MAX_PICTURE)
def read_file(runner, body):
    """The files of a project, or what is inside one of them. Only what the owner asked to see."""
    item = Reading.objects.filter(pk=number(body, 'id', 2**31 - 1), project__runner=runner, project__enabled=True, state=Reading.State.LOOKING).first()
    if not item:
        raise BadRequest('Unknown file')
    values = {'state': Reading.State.DONE, 'problem': '', 'data': None, 'picture': None}
    if problem := text(body, 'error', 300, required=False):
        values.update(state=Reading.State.FAILED, problem=problem)
    else:
        values['commit'] = commit_of(body)
        values['data'] = files.names(rows(body, 'files', files.MOST), number(body, 'left', 10**9)) if not item.path else {
            'kind': text(body, 'kind', 8), 'size': number(body, 'size', 2**40), 'text': files.text(body.get('text')),
            'cut': body.get('cut') is True, 'hidden': body.get('hidden') is True}
        if item.path and body['kind'] == 'picture':
            values['picture'] = files.picture(body.get('data'))
            values['data']['kind'] = 'picture' if values['picture'] else 'other'
        if not values['data'] or item.path and values['data']['text'] is None:
            raise BadRequest('Invalid files')
    Reading.objects.filter(pk=item.pk).update(**values, moved=timezone.now())
    return JsonResponse({'ok': True})


def read_files(data, patch):
    """The files of a change, as the server of the project worked them out."""
    files = rows(data, 'files', 300)
    if any(text(row, 'state', 7) not in ('new', 'gone', 'changed') for row in files):
        raise BadRequest('Invalid state')
    return [{'path': text(row, 'path', 400, required=False), 'state': row['state'], 'binary': row.get('binary') is True, 'cut': row.get('cut') is True,
             'runs': row.get('runs') if row.get('runs') in ('yes', 'no') else '',
             'patch': lines(row, 'patch', patch), **{name: number(row, name, 10**9) for name in ('added', 'removed')}} for row in files]


def commit_of(data, name='commit'):
    value = text(data, name, 64)
    if not going_back.valid(value):
        raise BadRequest(f'Invalid {name}')
    return value


def read_change(job, body):
    """What an agent changed. Only one that was allowed to can bring something."""
    data = body.get('change')
    if data is None or not job.works:
        return None
    if not isinstance(data, dict) or not re.fullmatch(rf'agents/{job.relay.number}(-[1-9][0-9]?)?', text(data, 'branch', 60)):
        raise BadRequest('Invalid change')
    test = data.get('test')
    return {'branch': data['branch'], 'commit': commit_of(data), 'base': commit_of(data, 'base'), 'title': text(data, 'title', 150),
            'files': read_files(data, 25_000), 'more': number(data, 'more', 1_000_000), 'left': number(data, 'left', 1_000_000),
            'test': {'command': text(test, 'command', 200), 'ok': test.get('ok') is True, 'before': test.get('before') is True,
                     'seconds': number(test, 'seconds', 100_000), 'tail': lines(test, 'tail', 4000)} if test is not None else None}


def read_seen(data):
    """What would change in a project, as its server worked it out."""
    if not isinstance(data, dict) or not re.fullmatch(r'[0-9a-f]{64}', text(data, 'mark', 64)):
        raise BadRequest('Invalid mark')
    files = read_files(data, 10_000)
    return {'mark': data['mark'], 'branch': text(data, 'branch', 200), 'unsaved': number(data, 'unsaved', 1_000_000), 'more': number(data, 'more', 1_000_000),
            'files': [{**row, 'clash': sent.get('clash') is True} for row, sent in zip(files, data['files'])]}


@runner_view
def undo(runner, body):
    """What going back would change, or how it went. A late answer about something done is still worth keeping."""
    item = Undo.objects.filter(pk=number(body, 'id', 2**60), project__runner=runner).first()
    problem, doing = text(body, 'error', 300, required=False), body.get('do') is True
    if item and doing:
        if problem:
            going_back.move(item, Undo.State.DOING, Undo.State.FAILED, problem=problem, seen=None)
        else:
            done = body.get('done')
            made = text(done, 'commit', 64)
            if not going_back.valid(made):
                raise BadRequest('Invalid commit')
            values = {'made': made, 'saved': text(done, 'saved', 200, required=False), 'problem': '', 'seen': None}
            going_back.move(item, Undo.State.DOING, Undo.State.DONE, **values) or going_back.move(item, Undo.State.FAILED, Undo.State.DONE, **values)
    elif item:
        values = {'state': Undo.State.FAILED, 'problem': problem} if problem else {'state': Undo.State.SEEN, 'seen': read_seen(body.get('seen'))}
        # It usually takes seconds and the owner is still there. When the server was off, they have left.
        if going_back.move(item, Undo.State.LOOKING, values.pop('state'), **values) and not problem and timezone.now() - item.created > timedelta(minutes=1):
            alerts.tell(item.project, 'It waits for you to decide whether to go back.', reverse('runners:undo', args=[item.pk]))
    return JsonResponse({'ok': True})


def read_out(data):
    """What would go to GitHub, as its server worked it out. What looks like a password is named, never told."""
    if not isinstance(data, dict) or not re.fullmatch(r'[0-9a-f]{64}', text(data, 'mark', 64)):
        raise BadRequest('Invalid mark')
    return {'mark': data['mark'], 'branch': text(data, 'branch', 200), 'private': data.get('private') is True, 'fresh': data.get('fresh') is True,
            'runs': data.get('runs') is True, 'sure': data.get('sure') is not False, 'files': read_files(data, 10_000),
            'found': [{'path': text(row, 'path', 400, required=False), 'line': number(row, 'line', 10**9), 'what': text(row, 'what', 60),
                       **{name: row.get(name) is True for name in ('sure', 'now')}} for row in rows(data, 'found', 60)],
            'commits': [{'id': commit_of(row, 'id'), 'author': text(row, 'author', 80, required=False), 'subject': text(row, 'subject', 220, required=False)}
                        for row in rows(data, 'commits', 60)],
            'passed': [text(row, 'path', 400) for row in rows(data, 'passed', 60)],
            **{name: number(data, name, 10**7) for name in ('count', 'more', 'hidden', 'passed_more')}}


@runner_view
def sends(runner, body):
    """What would go to GitHub, or how it went. A late answer about something sent is still worth keeping."""
    item = Send.objects.filter(pk=number(body, 'id', 2**60), project__runner=runner).first()
    problem, doing = text(body, 'error', 300, required=False), body.get('do') is True
    if item and problem:
        going_back.move(item, Send.State.DOING if doing else Send.State.LOOKING, Send.State.FAILED, problem=problem, seen=None)
    elif item and doing:
        done = body.get('done')
        values = {'commit': commit_of(done), 'count': number(done, 'count', 10**7), 'problem': '', 'seen': None}
        going_back.move(item, Send.State.DOING, Send.State.DONE, **values) or going_back.move(item, Send.State.FAILED, Send.State.DONE, **values)
    elif item:
        seen = body.get('seen')
        if (going_back.move(item, Send.State.LOOKING, Send.State.SEEN, seen=read_out(seen), repo=repo_of(seen, 'repo'), branch=seen['branch'])
                and timezone.now() - item.created > timedelta(minutes=1)):
            alerts.tell(item.project, 'It waits for you to decide whether to send it to GitHub.', reverse('runners:send', args=[item.pk]))
    return JsonResponse({'ok': True})


@runner_view
def keep_key(runner, body):
    """The server has a key, or has forgotten it. The closed one that waited here goes away in any case."""
    item = Variable.objects.select_related('project').filter(pk=number(body, 'id', 2**60), project__runner=runner, mark=text(body, 'mark', 32)).first()
    if problem := text(body, 'error', 300, required=False):
        if item:
            Variable.objects.filter(pk=item.pk, mark=item.mark).update(sealed=None, leaving=False, problem=problem)
        return JsonResponse({'ok': True})
    held = read_held(body)
    if item:
        Project.objects.filter(pk=item.project_id).update(held=held)
        mine = Variable.objects.filter(pk=item.pk, mark=item.mark)
        mine.delete() if item.leaving else mine.update(sealed=None, problem='')
    return JsonResponse({'ok': True})


@runner_view
def checked(runner, body):
    """How a check with the real keys went. Only the owner sees it."""
    item = Trial.objects.select_related('project').filter(pk=number(body, 'id', 2**60), project__runner=runner, state__in=[Trial.State.RUNNING, Trial.State.FAILED], said__isnull=True).first()
    if not item:
        return JsonResponse({'ok': True})
    values = {'state': Trial.State.FAILED, 'problem': problem} if (problem := text(body, 'error', 300, required=False)) else {
        'state': Trial.State.DONE, 'problem': '', 'ok': body.get('ok') is True, 'said': {
            'seconds': number(body, 'seconds', 100_000), 'tail': lines(body, 'tail', 4000),
            **{name: [text({'host': row}, 'host', 260) for row in rows(body, name, most)] for name, most in (('hosts', 5 * keys.MANY), ('refused', 5))}}}
    Trial.objects.filter(pk=item.pk).update(**values, moved=timezone.now())
    if timezone.now() - item.created > timedelta(minutes=1):
        alerts.tell(item.project, 'The check with your real keys has ended.', reverse('runners:keys', args=[item.project_id]) + '#check')
    return JsonResponse({'ok': True})


@runner_view
def joins(runner, body):
    """How joining an accepted change went. Saying it twice is harmless."""
    work = Work.objects.select_related('relay').filter(pk=number(body, 'id', 2**60), relay__project__runner=runner).first()
    problem = text(body, 'error', 300, required=False)
    if work and problem:
        values = {'files': [], 'state': Work.State.FAILED} if body.get('again') is True else {'state': Work.State.READY}
        works.move(work, Work.State.JOINING, values.pop('state'), problem=problem, **values)
    elif work:
        done = body.get('done')
        values = {'made': commit_of(done), 'problem': '' if done.get('tested') is True else 'The project had moved since the tests, so the result was not tested.', 'files': []}
        works.move(work, Work.State.JOINING, Work.State.JOINED, **values) or works.move(work, Work.State.READY, Work.State.JOINED, **values)
    return JsonResponse({'ok': True})


@runner_view
def folders(runner, body):
    """Why a requested project could not be started or linked. When it works, the project appears by itself."""
    number(body, 'id', 2**60)
    Start.objects.filter(pk=body['id'], runner=runner, state=Start.State.SENT).update(state=Start.State.FAILED, problem=text(body, 'error', 300))
    return JsonResponse({'ok': True})


@runner_view
def sign_in(runner, body):
    """Show the provider's link and one-time code to the owner. No credential passes through here."""
    account = runner.accounts.filter(name=text(body, 'account', 40)).first()
    if not account:
        raise BadRequest('Unknown account')
    state = body.get('state')
    if state == 'waiting':
        link, code = text(body, 'link', 200), text(body, 'code', 20)
        pattern = LINKS.get(account.provider)
        if not pattern or not pattern.fullmatch(link) or not re.fullmatch(r'[A-Z0-9-]{6,20}', code):
            raise BadRequest('Invalid link or code')
        cache.set(account.device_key, {'link': link, 'code': code}, CODE_LIFETIME.total_seconds())
        values = {'sign_in': state}
    elif state in ('done', 'failed'):
        cache.delete(account.device_key)
        values = {'sign_in': '' if state == 'done' else state}
        if state == 'done':
            values['ready'] = True
    else:
        raise BadRequest('Invalid state')
    Account.objects.filter(pk=account.pk).update(**values)
    return JsonResponse({'ok': True})


@runner_view
def claim(runner, body):
    """Hand over the oldest queued job. A runner works on one job at a time."""
    reply = {'job': None, 'sync': runner.sync_wanted, **errands(runner)}
    mine = Job.objects.filter(project__runner=runner)
    if not mine.filter(state__in=Job.OPEN).exists():
        return JsonResponse(reply)
    now = timezone.now()
    with transaction.atomic():
        # Asking for work means nothing is running there any more. Never retry on its behalf.
        lost = list(mine.filter(state=Job.State.RUNNING).values_list('pk', flat=True))
        if lost:
            mine.filter(pk__in=lost).update(state=Job.State.FAILED, error=Job.Error.INTERRUPTED, finished=now)
            for job in mine.filter(pk__in=lost).select_related('project'):
                transaction.on_commit(partial(alerts.after, job))
        accounts = {item.name: item for item in runner.accounts.all()}
        # Work for an account at its maximum, or for a project without budget, stays in the queue. The rest goes ahead.
        job = None if runner.paused else mine.filter(state=Job.State.QUEUED, project__enabled=True).exclude(
            account__in=[name for name, item in accounts.items() if item.waiting],
        ).exclude(project__in=budgets.over(runner.projects.all())).select_related('project', 'relay').order_by('created').first()
        if not job or not Job.objects.filter(pk=job.pk, state=Job.State.QUEUED).update(
                state=Job.State.RUNNING, started=now):
            return JsonResponse(reply)
    return JsonResponse({**reply, 'job': {
        'id': str(job.pk), 'project': job.project.key, 'account': job.account, 'kind': job.kind,
        'model': job.model, 'effort': job.effort, 'instructions': job.instructions, 'prompt': job.prompt,
        'language': runner.language, 'timeout_minutes': runner.timeout_minutes,
        # A new summary is written from the code, not from the previous one.
        'brief': '' if job.kind == Job.Kind.CARD else brief(job.project.card),
        'notes': notes_for(job), 'turn': turn(job), **desk.offer(job),
        'max_used': accounts[job.account].max_used if job.account in accounts else {},
        'room': job.relay.room if job.relay_id else 0,
    }})


@runner_view
def picture(runner, body, key, pk):
    """One picture of the thread, for the agent that is working on it now."""
    job = own_job(runner, key)
    found = Picture.objects.filter(pk=pk, relay=job.relay_id).first() if job.relay_id and job.state == Job.State.RUNNING else None
    if not found:
        raise BadRequest('Unknown picture')
    return JsonResponse({'data': b64encode(found.data).decode()})


@partial(runner_view, most=MAX_PICTURE)
def shown(runner, body, key):
    """A picture that an agent took of its own change, for the owner."""
    job = own_job(runner, key)
    if job.state != Job.State.RUNNING or not job.works:
        raise BadRequest('That work cannot send pictures')
    data = body.get('data')
    try:
        pictures.take(job, text(body, 'name', 60), b64decode(data if isinstance(data, str) else '', validate=True))
    except PhotoError as error:
        raise BadRequest(str(error)) from None
    return JsonResponse({'ok': True})


def own_job(runner, key):
    job = Job.objects.filter(pk=key, project__runner=runner).first()
    if not job:
        raise BadRequest('Unknown job')
    return job


@runner_view
def events(runner, body, key):
    """Append progress. Repeated deliveries are ignored. The reply says whether to stop."""
    job = own_job(runner, key)
    if job.state != Job.State.RUNNING:
        return JsonResponse({'cancel': True})
    entries = []
    for row in rows(body, 'events', 200):
        seq = row.get('seq') if isinstance(row, dict) else None
        if type(seq) is not int or not 0 <= seq < 100_000:
            raise BadRequest('Invalid seq')
        entries.append(JobEvent(job=job, seq=seq, text=text(row, 'text', 500)))
    if entries:
        JobEvent.objects.bulk_create(entries, ignore_conflicts=True)
    return JsonResponse({'cancel': job.cancel_requested, **errands(runner)})


@runner_view
def hold(runner, body, key):
    """Put a job back in the queue. Its account reached the owner's maximum before it started."""
    job = own_job(runner, key)
    values = ({'state': Job.State.CANCELLED, 'finished': timezone.now()} if job.cancel_requested
              else {'state': Job.State.QUEUED, 'started': None})
    Job.objects.filter(pk=job.pk, state=Job.State.RUNNING, events=None).update(**values)
    return JsonResponse({'ok': True})


@runner_view
def finish(runner, body, key):
    """Record the outcome once. Repeating the same outcome is harmless."""
    job = own_job(runner, key)
    state = body.get('state')
    if state not in (Job.State.DONE, Job.State.FAILED, Job.State.CANCELLED):
        raise BadRequest('Invalid state')
    error = text(body, 'error', 12, required=False)
    if error not in ('', *Job.Error.values) or (state == Job.State.FAILED) != bool(error):
        raise BadRequest('Invalid error')
    clean = {Job.Kind.ASK: clean_answer, Job.Kind.NOTE: clean_note, Job.Kind.CARD: clean_card}.get(job.kind, lambda data: desk.clean(job, data))
    result = clean(body.get('result')) if state == Job.State.DONE else None
    tokens = read_tokens(body)
    values = {'state': state, 'error': error, 'detail': text(body, 'detail', 300, required=False), 'result': result,
              'finished': timezone.now(), 'commit': text(body, 'commit', 64, required=False), 'plan': read_plan(body), **tokens,
              **read_cost(job, body, tokens)}
    change = read_change(job, body)
    with transaction.atomic():
        changed = Job.objects.filter(pk=job.pk, state=Job.State.RUNNING).update(**values)
        if changed:
            notebook.learn(job.project, body.get('result'), body.get('stale'))
        if changed and job.relay_id:
            Relay.objects.filter(pk=job.relay_id).update(moved=values['finished'])
            job.refresh_from_db()
            if job.works:
                works.keep(job, change)
            (desk if job.relay.managed else relays).advance(job)
    if changed:
        alerts.after(Job.objects.select_related('project').get(pk=job.pk))
    if not changed and job.state != state:
        return JsonResponse({'error': 'Job already closed'}, status=409)
    return JsonResponse({'ok': True})

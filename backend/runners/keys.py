"""The variables of a project: a test value that agents use, and a real key that only its server has. See dch_runner/keys.py.

A real key passes through here closed in the browser of the owner, and is forgotten when the server has it. Both the keys and the
checks are signed there with a password that Office never receives, so writing in this database is not enough to ask for one. What a check with
real keys said is only for the owner: no agent ever receives it, and the copies of the database leave it out.
"""
from datetime import timedelta
import json
import re
import secrets

from django.db.models import Q
from django.utils import timezone

from . import works
from .models import Trial, Variable, Work

NAME = re.compile(r'[A-Z][A-Z0-9_]{1,63}')
TAKEN = re.compile(r'PATH|HOME|SHELL|PWD|USER|TERM|LANG|ENV|IFS|PS4|CI|(?:LD|DYLD|BASH|SHELLOPTS|LC)(?:_.*)?|.*_PROXY|(?:PYTHON|CODEX_|CLAUDE_CO|GIT_(?!TOKEN)|GLIBC_|PERL5|RUBY|NPM_CONFIG_)[A-Z0-9_]*'
                   r'|NODE_(?:OPTIONS|PATH|USE_ENV_PROXY|EXTRA_CA_CERTS)|(?:GNU)?MAKEFLAGS|MAKEFILES|BASHOPTS|GCONV_PATH|LOCPATH|NLSPATH|TMPDIR|_?JAVA_(?:TOOL_)?OPTIONS')
PROOF = re.compile(r'[1-9][0-9]{9}\.[0-9a-f]{32}\.[A-Za-z0-9+/]{43}=')
HOST = re.compile(r'[a-z0-9.-]{4,253}(?::[1-9][0-9]{0,4})?')
# The shape that services give to their real keys. One of these must never become a test value.
REAL = re.compile(r'gh[pousr]_[A-Za-z0-9]{30}|github_pat_|glpat-|sk-ant-|sk-(?:proj|svcacct|admin)-|sk-[A-Za-z0-9]{40}|[sr]k_live_|whsec_|(?:AKIA|ASIA)[A-Z0-9]{16}|AIza[A-Za-z0-9_-]{30}|GOCSPX-'
                  r'|xox[abeoprs]-|SG\.[A-Za-z0-9_-]{20}|npm_[A-Za-z0-9]{30}|pypi-AgE|dop_v1_|hf_[A-Za-z0-9]{30}|PRIVATE KEY')
MANY, TEST, PIECES = 30, 500, 16
PATIENCE, KEPT, LATEST = {Trial.State.ASKED: timedelta(minutes=10), Trial.State.RUNNING: timedelta(minutes=15)}, timedelta(days=7), 5


def valid(name):
    return bool(NAME.fullmatch(name)) and not TAKEN.fullmatch(name)


def possible(project):
    """Whether its server gives variables to what runs in it."""
    return bool(works.possible(project) and project.runner.knows_keys)


def ready(project):
    """Whether its server also keeps real keys: its owner has made the password there."""
    return bool(possible(project) and project.runner.seal)


def order(project):
    """What the owner signs to check the project, as they see it. It has to come back the same."""
    return json.dumps({'project': project.key, 'command': project.check_command, 'commit': project.commit, 'given': sorted(given(project).items())}, ensure_ascii=False)


def listed(project):
    """Every name once: the ones written here and the ones that only the server has."""
    found = {item.name: {'name': item.name, 'test': item.test, 'item': item} for item in project.variables.all()}
    for name in project.held:
        found.setdefault(name, {'name': name, 'test': '', 'item': None})
    return [{**row, 'held': name in project.held, 'hosts': project.held.get(name, [])} for name, row in sorted(found.items())]


def given(project):
    """What the commands of agents and the tests find. Never a real key."""
    return {item.name: item.test for item in project.variables.all() if item.test and not item.leaving}


def sealed(text):
    """What the browser closed, when it has the shape of it. Nobody here can tell what is inside."""
    pieces = text.split(',')
    return pieces if 0 < len(pieces) <= PIECES and all(re.fullmatch(r'[A-Za-z0-9+/]{100,900}={0,2}', piece) for piece in pieces) else None


def hosts(rows):
    """The addresses that a server says each key may go to."""
    if not isinstance(rows, dict) or len(rows) > MANY or not all(
            NAME.fullmatch(name) and isinstance(items, list) and len(items) <= 5 and all(isinstance(item, str) and HOST.fullmatch(item) for item in items) for name, items in rows.items()):
        return None
    return rows


def wanted(runner):
    """Hand over a closed key, or a name to forget. Twice is harmless, so it goes on until the server answers."""
    item = Variable.objects.filter(Q(sealed__isnull=False) | Q(leaving=True), project__runner=runner, project__available=True).select_related('project').order_by('moved').first()
    return item and {'id': item.pk, 'mark': item.mark, 'project': item.project.key, 'name': item.name, **({'forget': True} if item.leaving else {'sealed': item.sealed, 'proof': item.proof})}


def settle():
    """Close the checks that nobody answered, and forget what the old ones said."""
    now = timezone.now()
    for state, patience in PATIENCE.items():
        Trial.objects.filter(state=state, moved__lt=now - patience).update(state=Trial.State.FAILED, moved=now, problem=(
            'The server did not answer. Nothing was run.' if state == Trial.State.ASKED else 'The server did not say how it went.'))
    Trial.objects.filter(moved__lt=now - KEPT).delete()


def check(project, user, proof, work=None):
    """Carry a check with the real keys that the owner has signed, on a change that waits for the owner or on the project as it is."""
    trial = Trial.objects.create(project=project, branch=work.branch if work else '', commit=work.commit if work else project.commit,
                                 title=work.title if work else '', command=project.check_command, given=given(project), proof=proof, user=user, moved=timezone.now())
    old = project.trials.values_list('pk', flat=True)[LATEST:]
    project.trials.filter(pk__in=list(old)).exclude(state__in=Trial.OPEN).delete()
    return trial


def to_check(runner):
    """Hand over one check, once."""
    waiting = Trial.objects.filter(project__runner=runner, state=Trial.State.ASKED)
    if not waiting.exists():
        return None
    settle()
    item = waiting.select_related('project__runner').order_by('moved').first()
    if not item:
        return None
    if not (item.project.usable and ready(item.project)):
        Trial.objects.filter(pk=item.pk, state=Trial.State.ASKED).update(state=Trial.State.FAILED, moved=timezone.now(), problem='This project cannot be checked from here now.')
        return None
    if not Trial.objects.filter(pk=item.pk, state=Trial.State.ASKED).update(state=Trial.State.RUNNING, moved=timezone.now()):
        return None
    return {'id': item.pk, 'project': item.project.key, 'branch': item.branch, 'commit': item.commit, 'command': item.command, 'given': item.given, 'proof': item.proof}


def changes(project):
    """The changes that wait for the owner and can be checked before deciding."""
    return Work.objects.filter(relay__project=project, state=Work.State.READY, complete=True).select_related('relay')


def mark():
    return secrets.token_hex(16)

"""Settings: servers, projects, accounts and limits. Nothing here can send a command or a path."""
import re
import secrets

from config import __version__
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import copies, faces, lists, tabs
from .api import PAIRING, PAIRING_SECONDS
from .confirm import SECONDS, needs_code, unlock, unlocked
from .models import Account, Change, Job, Logo, Project, Provider, Runner
from .templatetags.office import ago

NAME = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,39}')
SERVER = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,39}')  # The same as when it connects.
MODEL = re.compile(r'[A-Za-z0-9][A-Za-z0-9._:\[\]/-]{0,79}')
USUAL_MAXIMUM = 80  # A new account keeps a fifth of its plan for its owner. See D-009.
LANGUAGE = re.compile(r'[^\W\d_][\w ()-]{0,39}')


def note(request, text):
    Change.objects.create(user=request.user.get_username(), text=text[:300])
    messages.success(request, text)


# The page of GitHub where the owner makes the limited key of this site, with its name, its time and its only permission filled in.
NEW_KEY = ('https://github.com/settings/personal-access-tokens/new?name=Dev+Office'
           '&description=Bring+projects+and+send+accepted+changes&contents=write&expires_in=366')

TABS = {'servers': 'Servers', 'projects': 'Projects', 'accounts': 'Accounts', 'alerts': 'Notifications', 'copies': 'Copies',
        'changes': 'Changes'}
WITH_CODE = ('servers', 'projects', 'accounts')  # What can be changed there needs the phone code.


def back(tab):
    return redirect(reverse('runners:settings') + f'?tab={tab}')


def model_choices():
    """Suggest what each runner's programs accept. Any other valid name can be typed."""
    found = {}
    for runner in Runner.objects.all():
        for provider in runner.providers:
            known = found.setdefault(provider['name'], [])
            known += [name for name in provider['models'] if name not in known]
    return found


@staff_member_required
def index(request):
    runners = list(Runner.objects.prefetch_related('projects', 'accounts__agents__project', 'accounts__logo'))
    accounts = [account for runner in runners for account in runner.accounts.all()]
    for account in accounts:
        account.suggestions = account.program.get('models', [])
        account.others = [other for other in accounts if other.runner_id == account.runner_id and other != account]
        used = {}
        for agent in account.agents.all():
            used.setdefault(agent.project, []).append(agent)
        account.used_by = sorted(used.items(), key=lambda row: (row[0] is None, row[0].key if row[0] else ''))
    from .alert_views import context as alert_context  # It uses the helpers above.
    tab, alerts, copied = tabs.chosen(request, TABS), alert_context(), copies.latest()
    offered = [project for runner in runners if runner.token_sha256 for project in runner.projects.all() if project.available]
    hints = {
        'servers': f'{sum(1 for runner in runners if runner.online)} of {len(runners)} connected' if runners else 'None yet',
        'projects': f'{sum(1 for project in offered if project.enabled)} of {len(offered)} enabled' if offered else 'None yet',
        'accounts': f'{sum(1 for account in accounts if account.ready)} of {len(accounts)} connected' if accounts else 'None yet',
        'alerts': f'{len(alerts["devices"])} browser{"" if len(alerts["devices"]) == 1 else "s"}' if alerts['devices'] else 'Off',
        'copies': f'Last one {ago(copied)}' if copied else 'None yet', 'changes': 'Who changed what'}
    return render(request, 'runners/settings.html', {
        **alerts, 'version': __version__, 'tab': tab, 'tabs': tabs.row(request.path, TABS, tab, hints, 'settings'),
        'asks_code': tab in WITH_CODE and not unlocked(request),
        'runners': runners, 'active': [runner for runner in runners if runner.token_sha256],
        'accounts': accounts, 'providers': Provider.choices,
        'live': any(account.signing_in for account in accounts),
        'unlocked': unlocked(request), 'unlock_minutes': SECONDS // 60,
        'new_key': NEW_KEY, 'pairing': bool(cache.get(PAIRING)), 'page': lists.page(request, Change.objects.all()) if tab == 'changes' else None,
        'copied': copied, 'copies_kept': len(copies.saved()),
        'office_url': request.build_absolute_uri('/').rstrip('/'),
    })


@staff_member_required
@require_POST
def confirm(request):
    error = unlock(request)
    if error:
        messages.error(request, error)
    after = request.POST.get('next', '')
    if re.fullmatch(r'(undo|send|keys)-[0-9]{1,15}', after):
        return redirect(f'runners:{after[:4]}', int(after[5:]))
    if re.fullmatch(r'agent-[0-9]{1,15}', after):
        return redirect(reverse('runners:agent', args=[int(after.removeprefix('agent-'))]) + '#level')
    return redirect('runners:project-new') if after == 'project-new' else back(after if after in TABS else 'servers')


@staff_member_required
@require_POST
@needs_code
def open_pairing(request):
    cache.set(PAIRING, secrets.token_hex(8), PAIRING_SECONDS)
    return back('servers')


@staff_member_required
@require_POST
@needs_code
def finish_pairing(request):
    """The code came from the new server's own terminal, so typing it proves which one it is."""
    code = re.sub(r'[^A-Z0-9]', '', request.POST.get('code', '').upper())[:20]
    offer = cache.get(f'{PAIRING}:{code}') if code else None
    if not offer:
        messages.error(request, 'That code does not exist or has expired. Copy it from the server\'s terminal.')
        return back('servers')
    try:
        with transaction.atomic():
            runner, _ = Runner.objects.get_or_create(name=offer['name'])
            if not Runner.objects.filter(pk=runner.pk, token_sha256=None).update(token_sha256=offer['token_sha256']):
                raise IntegrityError
    except IntegrityError:
        messages.error(request, f'A server called {offer["name"]} already exists. Revoke it first or use another name.')
        return back('servers')
    cache.delete_many([PAIRING, f'{PAIRING}:{code}'])
    note(request, f'Server {runner.name} connected.')
    return back('servers')


@staff_member_required
@require_POST
def update_runner(request, pk):
    runner = get_object_or_404(Runner, pk=pk)
    language = request.POST.get('language', '').strip()
    minutes = request.POST.get('timeout_minutes', '').strip()
    if (language and not LANGUAGE.fullmatch(language)) or (minutes and not (
            minutes.isascii() and minutes.isdigit() and 1 <= int(minutes[:4]) <= runner.max_minutes)):
        messages.error(request, f'Check the language and the minutes (1 to {runner.max_minutes}).')
        return back('servers')
    name = request.POST.get('name', runner.name).strip()
    if not SERVER.fullmatch(name) or Runner.objects.filter(name=name).exclude(pk=pk).exists():
        messages.error(request, 'Choose another name: letters, numbers, dots and hyphens, and not the name of another server.')
        return back('servers')
    paused = request.POST.get('paused') == 'on'
    Runner.objects.filter(pk=pk).update(name=name, language=language, timeout_minutes=minutes or None, paused=paused)
    if name != runner.name:
        note(request, f'Server {runner.name} is now called {name}.')
    note(request, f'{name}: {"paused" if paused else "active"}, '
                  f'{minutes or runner.max_minutes} min per request, language: {language or "the server's"}.')
    return back('servers')


@staff_member_required
@require_POST
@needs_code
def go_back(request, pk):
    """Use again the copy of a program from before its last update. It is already on the server, so nothing is installed."""
    runner = get_object_or_404(Runner, pk=pk)
    row = next((row for row in runner.programs if row['name'] == request.POST.get('program') and row.get('previous')), None)
    if not row or row['previous'] != request.POST.get('to') or not runner.token_sha256:
        messages.error(request, 'That copy is not on the server any more.')
    else:
        Runner.objects.filter(pk=pk).update(back={'name': row['name'], 'to': row['previous']})
        note(request, f'{runner.name}: the agents go from {row["title"]} {row["version"]} to {row["previous"]}.')
    return back('servers')


@staff_member_required
@require_POST
def revoke(request, pk):
    """Closing access never needs the phone code."""
    runner = get_object_or_404(Runner, pk=pk)
    Runner.objects.filter(pk=pk).update(token_sha256=None)
    note(request, f'Server {runner.name} revoked: it can no longer connect.')
    return back('servers')


@staff_member_required
@require_POST
@needs_code
def enable_project(request, pk):
    item = get_object_or_404(Project, pk=pk)
    Project.objects.filter(pk=pk).update(enabled=True)
    note(request, f'Project {item.key} enabled.')
    return back('projects')


@staff_member_required
@require_POST
def disable_project(request, pk):
    item = get_object_or_404(Project, pk=pk)
    with transaction.atomic():
        Project.objects.filter(pk=pk).update(enabled=False)
        item.jobs.filter(state=Job.State.QUEUED).update(state=Job.State.CANCELLED, finished=timezone.now())
        item.jobs.filter(state=Job.State.RUNNING).update(cancel_requested=True)
    note(request, f'Project {item.key} disabled.')
    return back('projects')


@staff_member_required
@require_POST
@needs_code
def add_account(request):
    runner = get_object_or_404(Runner, pk=request.POST.get('runner') or 0)
    name, provider = request.POST.get('name', '').strip(), request.POST.get('provider', '')
    if not NAME.fullmatch(name) or provider not in Provider.values:
        messages.error(request, 'Use letters, numbers, hyphens or underscores in the name and choose a provider.')
        return back('accounts')
    _, created = Account.objects.get_or_create(runner=runner, name=name, defaults={
        'provider': provider, 'max_session': USUAL_MAXIMUM, 'max_week': USUAL_MAXIMUM})
    if not created:
        messages.error(request, f'An account called {name} already exists on {runner.name}.')
        return back('accounts')
    Runner.objects.filter(pk=runner.pk).update(sync_wanted=True)
    note(request, f'Account {name} ({Provider(provider).label}) added on {runner.name}.')
    return back('accounts')


@staff_member_required
@require_POST
def update_account(request, pk):
    account = get_object_or_404(Account, pk=pk)
    model = request.POST.get('model', '').strip()
    if model and not MODEL.fullmatch(model):
        messages.error(request, 'That model name is not valid.')
        return back('accounts')
    top = [request.POST.get(name, '').strip() for name in ('max_session', 'max_week')]
    if any(value and not (value.isascii() and value.isdigit() and 1 <= int(value[:4]) <= 100) for value in top):
        messages.error(request, 'Each maximum is a percentage from 1 to 100, or empty.')
        return back('accounts')
    price = request.POST.get('price', '').strip()
    if price and not (price.isascii() and price.isdigit() and len(price) < 6):
        messages.error(request, 'What you pay is a whole number of dollars, or empty.')
        return back('accounts')
    session, week = (int(value) if value else None for value in top)
    Account.objects.filter(pk=pk).update(model=model, max_session=session, max_week=week, price=int(price) if price else None)
    limits = [f'{words} {value}%' for words, value in (('5 hours', session), ('week', week)) if value]
    note(request, f'Account {account.name}: default model is {model or "the provider's"}, '
                  f'maximum: {", ".join(limits) or "none"}.')
    return back('accounts')


@staff_member_required
def logo(request, pk):
    """The logo of an account. Sending the form changes it or takes it away. Like a photo, it changes nothing that agents do."""
    account = get_object_or_404(Account, pk=pk)
    if request.method != 'POST':
        return HttpResponse(bytes(get_object_or_404(Logo, account=account).image), content_type='image/jpeg')
    if 'remove' in request.POST:
        Logo.objects.filter(account=account).delete()
        note(request, f'Logo of the {account.name} account removed.')
    elif 'logo' not in request.FILES:
        messages.error(request, 'Choose a picture first.')
    else:
        try:
            faces.save_logo(account, request.FILES['logo'])
            note(request, f'Logo of the {account.name} account changed.')
        except faces.PhotoError as error:
            messages.error(request, str(error))
    return back('accounts')


@staff_member_required
@require_POST
def delete_account(request, pk):
    account = get_object_or_404(Account, pk=pk)
    if account.in_file and account.ready:
        messages.error(request, 'That account is written in the server\'s own file. Remove it there first.')
        return back('accounts')
    account.delete()
    Runner.objects.filter(pk=account.runner_id).update(sync_wanted=True)
    note(request, f'Account {account.name} removed, together with its agents. Its session stays on the server.')
    return back('accounts')


@staff_member_required
@require_POST
@needs_code
def sign_in(request, pk):
    account = get_object_or_404(Account.objects.select_related('runner'), pk=pk)
    if not account.program.get('sign_in') or not account.program.get('version'):
        messages.error(request, 'That account cannot be connected from here.')
    elif not account.signing_in:
        Account.objects.filter(pk=pk).update(sign_in=Account.SignIn.REQUESTED, sign_in_at=timezone.now())
        note(request, f'Sign-in requested for the {account.name} account.')
    return back('accounts')

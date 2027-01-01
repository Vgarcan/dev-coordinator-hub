"""Keys and variables of a project, and its check with the real keys. Everything that changes here needs the phone code."""
from functools import wraps

from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import keys, lists, tabs
from .confirm import SECONDS, unlocked
from .models import Project, Trial, Variable
from .settings_views import note


def deciding(view):
    """For what the owner does here: it arrives with the project, and only after the phone code."""
    @staff_member_required
    @require_POST
    @wraps(view)
    def wrapped(request, pk):
        project = get_object_or_404(Project.objects.select_related('runner'), pk=pk)
        problem = ('Type the code from your phone first.' if not unlocked(request) else
                   'This server cannot give variables to this project.' if not keys.possible(project) else view(request, project))
        if problem:
            messages.error(request, problem)
        return redirect('runners:keys', pk)
    return wrapped


@staff_member_required
def index(request, pk):
    keys.settle()
    project = get_object_or_404(Project.objects.select_related('runner'), pk=pk)
    rows, trials = keys.listed(project), list(project.trials.all()[:3])
    name = request.GET.get('name', '')
    return render(request, 'runners/keys.html', {
        'project': project, 'tabs': tabs.of_project(project, 'team'), 'possible': keys.possible(project), 'ready': keys.ready(project), 'order': keys.order(project), 'rows': rows, 'trials': trials,
        'edit': next((row for row in rows if row['name'] == name), None), 'real': [row for row in rows if row['held']],
        'reach': sorted({host for items in project.held.values() for host in items}), 'changes': keys.changes(project), 'chosen': lists.number(request, 'change'),
        'busy': any(trial.is_open for trial in trials), 'moving': any(row['item'] and row['item'].moving for row in rows),
        'after': f'keys-{project.pk}', 'unlocked': unlocked(request), 'unlock_minutes': SECONDS // 60})


@deciding
def save(request, project):
    """Keep a variable. Its real key arrives closed, and waits here until the server takes it."""
    name, test, closed = request.POST.get('name', '').strip(), request.POST.get('test', '').strip(), request.POST.get('sealed', '')
    sealed, held, proof = keys.sealed(closed) if closed else None, name in project.held, request.POST.get('proof', '')
    if not keys.valid(name):
        return 'Write a name such as SHOP_API_KEY: capital letters, numbers and underscores. A few names belong to the system.'
    if len(test) > keys.TEST or not test.isprintable():
        return f'The test value has to be one line of {keys.TEST} characters at most.'
    if keys.REAL.search(test):
        return 'That test value looks like a real key, and agents would read it. Write it as the real key and leave an invented one for them.'
    if closed and not (sealed and keys.PROOF.fullmatch(proof)):
        return 'The real key did not arrive closed, so it was not kept. Load the page again and type it once more.'
    if sealed and not keys.ready(project):
        return f'{project.runner.name} has no keys password yet.'
    if not test and not sealed and not held:
        return 'Write a test value, a real key or both.'
    with transaction.atomic():
        Project.objects.select_for_update().get(pk=project.pk)
        if not project.variables.filter(name=name).exists() and project.variables.count() >= keys.MANY:
            return f'A project can have {keys.MANY} at most.'
        values = {'test': test, 'leaving': False, 'problem': '', 'moved': timezone.now(), 'mark': keys.mark(), **({'sealed': sealed, 'proof': proof} if sealed else {})}
        Variable.objects.update_or_create(project=project, name=name, defaults=values)
    note(request, f'{project.title}: {name} saved{", with a new real key on its way to " + project.runner.name if sealed else ""}.')


@deciding
def remove(request, project):
    name = request.POST.get('name', '')
    if name in project.held or project.variables.filter(name=name, sealed__isnull=False).exists():  # It may be there by now.
        Variable.objects.update_or_create(project=project, name=name, defaults={'leaving': True, 'sealed': None, 'problem': '', 'mark': keys.mark(), 'moved': timezone.now()})
    elif not project.variables.filter(name=name).delete()[0]:
        return 'That was already removed.'
    note(request, f'{project.title}: {name} removed.')


@deciding
def command(request, project):
    """The command of the check. It is the owner who writes it: no agent can."""
    words = ' '.join(request.POST.get('command', '').split())
    if len(words) > 200 or not words.isprintable():
        return 'Write the command in one line of 200 characters at most.'
    Project.objects.filter(pk=project.pk).update(check_command=words)
    note(request, f'{project.title}: {f"checks with {words}" if words else "no check with real keys"}.')


@deciding
def check(request, project):
    """Run it once, on exactly what was on the screen and signed there."""
    keys.settle()
    proof = request.POST.get('proof', '')
    chosen = request.POST.get('change', '')
    work = keys.changes(project).filter(commit=chosen).first() if chosen else None
    if not project.check_command or not project.held:
        return 'Write the command of the check and keep a real key first.'
    if not keys.ready(project):
        return f'{project.runner.name} has no keys password yet.'
    if request.POST.get('order') != keys.order(project):
        return 'The project, its command or a test value has changed since you looked. Read it again.'
    if not keys.PROOF.fullmatch(proof):
        return 'The check was not signed in your browser, so it was not asked for. Load the page again and type the keys password.'
    if chosen and not work:
        return 'That change is not the one you were looking at. Read it again.'
    with transaction.atomic():
        Project.objects.select_for_update().get(pk=project.pk)
        if project.trials.filter(state__in=Trial.OPEN).exists():
            return 'A check is running already.'
        keys.check(project, request.user.get_username(), proof, work)
    note(request, f'{project.title}: check with the real keys of {f"“{work.title}”" if work else "the project as it is"}.')

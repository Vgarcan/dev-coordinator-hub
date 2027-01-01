"""Start a project from here, or bring one that already exists on a server. The server does the work: see dch_runner/places.py."""
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .confirm import SECONDS, unlocked
from .models import Project, Runner, Start
from .settings_views import NAME, note

SHOWN = 6


def servers():
    return [runner for runner in Runner.objects.exclude(token_sha256=None) if runner.places]


def ask(request):
    """Check what the owner wrote and leave it for the server. Returns a problem in words."""
    if not unlocked(request):
        return 'Type the code from your phone first.'
    kind, number = request.POST.get('kind', ''), request.POST.get('runner', '')
    runner = next((item for item in servers() if str(item.pk) == number), None)
    if not runner or kind not in Start.Kind.values:
        return 'That server cannot start projects.'
    source = request.POST.get('source', '') if kind != Start.Kind.NEW else ''
    if kind == Start.Kind.LINK and source not in runner.places['existing']:
        return 'Choose one of the projects on the list.'
    if kind == Start.Kind.GITHUB and source not in [row['name'] for row in runner.repositories]:
        return 'Choose one of the repositories on the list.'
    name = request.POST.get('name', '').strip() or source.rpartition('/')[2]
    about = request.POST.get('about', '').replace('\x00', '').strip()
    if not NAME.fullmatch(name.replace('.', '-')):
        return 'Use up to 40 letters, numbers, hyphens, dots or underscores in the name, without spaces.'
    if len(about) > 2000:
        return 'Describe it in 2000 characters at most.'
    if runner.projects.filter(key=f'{runner.places["folder"]}/{name}', available=True).exists() or runner.starts.filter(
            name=name, state__in=[Start.State.REQUESTED, Start.State.SENT]).exists():
        return f'There is already a project called {name}.'
    Start.objects.create(runner=runner, kind=kind, name=name, about=about if kind == Start.Kind.NEW else '', source=source)
    note(request, f'{Start.Kind(kind).label} requested on {runner.name}: {name}{f" ({source})" if source else ""}.')
    return ''


@staff_member_required
def index(request):
    if request.method == 'POST':
        problem = ask(request)
        if not problem:
            return redirect('runners:project-new')
        messages.error(request, problem)
    latest = list(Start.objects.select_related('runner', 'project')[:SHOWN])
    return render(request, 'runners/project_new.html', {
        'servers': servers(), 'runners': Runner.objects.exclude(token_sha256=None), 'latest': latest, 'typed': request.POST,
        'live': any(item.is_open and not item.silent for item in latest), 'unlocked': unlocked(request), 'unlock_minutes': SECONDS // 60,
        'waiting': Project.objects.filter(enabled=False, available=True).count()})


@staff_member_required
@require_POST
def dismiss(request, pk):
    """Take a finished or failed request off the list. The project stays as it is."""
    item = get_object_or_404(Start, pk=pk)
    if not item.is_open or item.silent:
        item.delete()
    return redirect('runners:project-new')

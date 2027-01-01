"""The workspace screens. They read jobs and settings; every change lives in the runners application."""
from django.contrib.admin.views.decorators import staff_member_required
from django.db.models import Count, Q
from django.shortcuts import render
from django.views.decorators.http import require_POST

from runners import lists, threads
from runners.models import Account, Agent, Job
from runners.office import CHOSEN, REVIEW, Activity, active, chosen, mark_read, next_step, requests, selected, tiles
from runners.views import back, fix_url

COLUMN = 10  # Cards of each column of the board. The list has the rest.

FILTERS = {
    'open': ('In progress', Q(state__in=Job.OPEN)),
    'review': ('To review', REVIEW),
    'done': ('Done', Q(state=Job.State.DONE) & ~REVIEW),
    'failed': ('Failed', Q(state=Job.State.FAILED)),
}


@staff_member_required
def home(request):
    """Bring all modules and what needs the owner within a single tap."""
    project = chosen(request)
    return render(request, 'dashboard/home.html', {
        'counts': tiles(project), 'events': Activity(project)[:5], 'next_step': next_step(),
        'usage': Account.objects.filter(usage__isnull=False, ready=True, runner__token_sha256__isnull=False),
    })


@staff_member_required
@require_POST
def choose(request):
    """Work on one project, or on all of them. It is remembered in this browser until it changes."""
    project = active(request.POST.get('project'))
    if project:
        request.session[CHOSEN] = project.pk
    else:
        request.session.pop(CHOSEN, None)
    return back(request, 'dashboard:home')


@staff_member_required
def task_list(request):
    """The same jobs as a feed or as a board, with the filters in the address."""
    project, status = selected(request), request.GET.get('status', '')
    query, agent = lists.words(request), request.GET.get('agent', '')[:40]
    everything = requests(project).prefetch_related('events')
    if agent:
        everything = everything.filter(agent=agent)
    if query:
        everything = everything.filter(Q(prompt__icontains=query) | Q(relay__prompt__icontains=query) | Q(project__key__icontains=query) | Q(agent__icontains=query))
    counts = everything.aggregate(all=Count('pk'), queued=Count('pk', filter=Q(state=Job.State.QUEUED)), **{key: Count('pk', filter=rule) for key, (_, rule) in FILTERS.items()})
    status = status if status in FILTERS else ''
    jobs = everything.filter(FILTERS[status][1]) if status else everything
    context = {
        'mode': 'board' if request.GET.get('mode') == 'board' else 'list', 'status': status, 'search': query, 'agent': agent,
        'filters': [('', 'All', counts['all']), *((key, label, counts[key]) for key, (label, _) in FILTERS.items())],
        'agents': Agent.objects.order_by('name').values_list('name', flat=True).distinct(), 'filtered': bool(status or query or agent or project),
        'opened': counts['open'],
    }
    if context['mode'] == 'board':
        context['columns'] = [
            (title, found[:COLUMN], total, status if total > COLUMN else None) for title, found, total, status in (
                ('Queued', everything.filter(state=Job.State.QUEUED), counts['queued'], 'open'),
                ('Working', everything.filter(state=Job.State.RUNNING), counts['open'] - counts['queued'], 'open'),
                ('To review', everything.filter(REVIEW), counts['review'], 'review'),
                ('Finished', everything.exclude(REVIEW).exclude(state__in=Job.OPEN), counts['all'] - counts['open'] - counts['review'], ''))]
    else:
        context |= {'page': lists.page(request, jobs, 15), 'events': Activity(project)[:4]}
    return render(request, 'dashboard/tasks.html', context)


@staff_member_required
def conversations(request):
    """Every thread, the one that moved last first, and one of them open beside the list. A phone shows one or the other."""
    query, wanted = lists.words(request), lists.key(request, 'open')
    found = threads.inbox(selected(request))
    if query:
        found = threads.search(found, query)
    opened = found.filter(pk=wanted).first() if wanted else None
    if opened:
        mark_read(relay=opened)
    page = lists.page(request, found, 20, opened and found.filter(moved__gt=opened.moved).count())
    reading = opened or next(iter(page), None)
    return render(request, 'dashboard/conversations.html', {
        'page': page, 'search': query, 'opened': opened, 'reading': reading, **(threads.context(request, reading) if reading else {}),
        'fix_url': reading and fix_url(reading.last),
        'newer': reading and found.filter(moved__gt=reading.moved).last(), 'older': reading and found.filter(moved__lt=reading.moved).first()})


@staff_member_required
def activity(request):
    return render(request, 'dashboard/activity.html', {'page': lists.page(request, Activity(selected(request)), 40)})


@staff_member_required
def governance(request):
    return render(request, 'dashboard/governance.html')

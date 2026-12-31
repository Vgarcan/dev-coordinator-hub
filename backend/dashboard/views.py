"""The workspace screens. They read jobs and settings; every change lives in the runners application."""
from django.contrib.admin.views.decorators import staff_member_required
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.shortcuts import render

from runners.models import Account, Agent, Job
from runners.office import REVIEW, activity as recent, attention, next_step, requests, selected, tiles

from .catalogue import PROJECTS, planning_records, timeline_data

FILTERS = {
    'open': ('In progress', Q(state__in=Job.OPEN)),
    'review': ('To review', REVIEW),
    'done': ('Done', Q(state=Job.State.DONE) & ~REVIEW),
    'failed': ('Failed', Q(state=Job.State.FAILED)),
}


@staff_member_required
def home(request):
    """Bring all modules and what needs the owner within a single tap."""
    project = selected(request)
    return render(request, 'dashboard/home.html', {
        'counts': tiles(project), 'attention': attention(project), 'events': recent(project, 5), 'next_step': next_step(),
        'usage': Account.objects.filter(usage__isnull=False, ready=True, runner__token_sha256__isnull=False),
    })


@staff_member_required
def task_list(request):
    """The same jobs as a feed or as a board, with the filters in the address."""
    project, status = selected(request), request.GET.get('status', '')
    query, agent = request.GET.get('q', '').strip()[:100], request.GET.get('agent', '')[:40]
    everything = requests(project).prefetch_related('events')
    if agent:
        everything = everything.filter(agent=agent)
    if query:
        everything = everything.filter(Q(prompt__icontains=query) | Q(project__key__icontains=query) | Q(agent__icontains=query))
    counts = everything.aggregate(all=Count('pk'), **{key: Count('pk', filter=rule) for key, (_, rule) in FILTERS.items()})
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
            ('Queued', everything.filter(state=Job.State.QUEUED)), ('Working', everything.filter(state=Job.State.RUNNING)),
            ('To review', everything.filter(REVIEW)),
            ('Finished', everything.exclude(REVIEW).exclude(state__in=Job.OPEN)[:12])]
    else:
        context |= {'page': Paginator(jobs, 15).get_page(request.GET.get('page')), 'events': recent(project, 4)}
    return render(request, 'dashboard/tasks.html', context)


@staff_member_required
def conversations(request):
    """What was asked and what was answered, one conversation per job."""
    jobs = requests(selected(request)).filter(Q(kind=Job.Kind.ASK) | Q(result__action='answer'), state=Job.State.DONE)
    return render(request, 'dashboard/conversations.html', {'page': Paginator(jobs, 20).get_page(request.GET.get('page'))})


@staff_member_required
def activity(request):
    return render(request, 'dashboard/activity.html', {'events': recent(selected(request))})


@staff_member_required
def planning(request, section):
    """Stories may be in the backlog or assigned to one sprint in their project."""
    project = request.GET.get('project', '')
    stories, sprints = planning_records(project if project in PROJECTS else '')
    story, sprint = request.GET.get('story', '')[:40], request.GET.get('sprint', '')[:40]
    if section == 'stories':
        stories = [s for s in stories if (not story or s['id'] == story) and (not sprint or (s['sprint'] or 'backlog') == sprint)]
    else:
        sprints = [s for s in sprints if not sprint or s['id'] == sprint]
    return render(request, 'dashboard/planning.html', {
        'section': section, 'stories': stories, 'sprints': sprints, 'chosen': sprint or story})


@staff_member_required
def timeline(request):
    project = request.GET.get('project', '')
    return render(request, 'dashboard/timeline.html', {'schedule': timeline_data(project if project in PROJECTS else '')})


@staff_member_required
def governance(request):
    return render(request, 'dashboard/governance.html')


@staff_member_required
def api_guide(request):
    return render(request, 'dashboard/api.html')

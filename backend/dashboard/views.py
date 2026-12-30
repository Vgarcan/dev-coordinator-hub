"""Server-rendered destinations with scoped GET links and progressive Fetch."""
from django.conf import settings
from django.shortcuts import redirect, render

from .catalogue import ATTENTION, DATA, PROJECTS, STORIES, navigation, planning_records, scoped, timeline_data


def _project(request):
    return navigation(request)['selected_project']


def home(request):
    """Bring all modules and the priority queue within a single tap."""
    project = _project(request)
    tasks = scoped('tasks', project)
    threads = scoped('threads', project)
    stories, sprints = planning_records(project)
    attention = [task for task in tasks if task['status'] in ATTENTION]
    return render(request, 'dashboard/home.html', {
        'tasks': tasks, 'attention_tasks': attention, 'attention_count': len(attention),
        'threads': threads, 'events': scoped('events', project), 'view_label': 'Cockpit',
        'stories': stories, 'sprints': sprints, 'agents': DATA['agents'],
        'active_count': sum(s['state'] == 'Active' for s in sprints),
        'done_count': sum(t['status'] == 'done' for t in tasks),
    })


def planning(request, section):
    """Stories may be in the backlog or assigned to one sprint in their project."""
    project = '' if section == 'projects' else _project(request)
    stories, sprints = planning_records(project)
    story = request.GET.get('story', '')[:40]
    if story and section == 'stories':
        stories = [s for s in stories if s['id'] == story]
    sprint = request.GET.get('sprint', '')[:40]
    if sprint and section == 'stories':
        stories = [s for s in stories if (s['sprint'] or 'backlog') == sprint]
    if sprint and section == 'sprints':
        sprints = [s for s in sprints if s['id'] == sprint]
    label = {'projects': 'Projects', 'stories': 'User stories', 'sprints': 'Sprints'}[section]
    return render(request, 'dashboard/planning.html', {
        'section': section, 'view_label': label, 'stories': stories, 'sprints': sprints,
        'sprint_filter': sprint, 'story_filter': story, 'project_rows': [
            {**p, 'count': len(scoped('stories', p['id']))} for p in DATA['projects']
        ],
    })


def task_list(request):
    """Preserve project/story filters while switching between list and board."""
    status = request.GET.get('status', '')
    if status not in dict(DATA['statuses']) and status != 'attention':
        status = ''
    query = request.GET.get('q', '').strip()[:100]
    project = _project(request)
    story = request.GET.get('story', '')[:40]
    # Native form submission can keep a hidden story from the previous project.
    if project and story in STORIES and STORIES[story]['project'] != project:
        story = ''
    candidates = scoped('tasks', project)
    threads = {t['task']: t for t in scoped('threads', project) if t['messages']}
    # Surface the most recent discussions first. Never read private API messages.
    feed = sorted(candidates, key=lambda t: threads[t['id']]['messages'][-1]['time']
                  if t['id'] in threads else '', reverse=True)
    tasks = [
        {**task, 'thread': threads.get(task['id']), 'project_name': PROJECTS[task['project']],
         'initials': ''.join(word[0] for word in PROJECTS[task['project']].split())[:2]}
        for task in feed
        if (not status or task['status'] == status or
            (status == 'attention' and task['status'] in ATTENTION))
        and (not story or task['story'] == story)
        and (not query or query.casefold() in ' '.join(
            (task['id'], task['title'], task['repository'], task['agent'], task['story'])
        ).casefold())
    ]
    mode = 'board' if request.GET.get('mode') == 'board' else 'list'
    groups = (
        ('Planned', {'draft', 'ready', 'preparing'}),
        ('In progress', {'running', 'review', 'waiting_approval'}),
        ('Blocked', {'blocked', 'failed', 'auth_required'}),
        ('Closed', {'done', 'cancelled'}),
    )
    return render(request, 'dashboard/tasks.html', {
        'quick_filters': [('', 'All'), ('attention', 'Attention'), ('ready', 'Ready'), ('done', 'Done')],
        'status_text': dict(DATA['statuses']).get(status, ''),
        'events': scoped('events', project),
        'mode': mode, 'selected_story': story, 'story': STORIES.get(story),
        'board_columns': [(name, [t for t in tasks if t['status'] in states])
                          for name, states in groups],
        'tasks': tasks, 'total_tasks': len(candidates),
        'status_choices': [('attention', 'Needs attention'), *DATA['statuses']],
        'selected_status': status, 'search': query,
        'is_filtered': bool(status or query or project or story), 'view_label': 'Work items',
    })


def agent_gallery(request):
    if not getattr(settings, 'DEMO_WORKSPACE', False):
        return redirect('runners:agents')
    return render(request, 'dashboard/agents.html', {
        'agents': DATA['agents'], 'view_label': 'Agents',
    })


def conversations(request):
    """Public examples only. Private API messages never enter this response."""
    task_id = request.GET.get('task', '')[:40]
    threads = [t for t in scoped('threads', _project(request)) if not task_id or t['task'] == task_id]
    return render(request, 'dashboard/conversations.html', {
        'threads': threads, 'selected_task': task_id, 'view_label': 'Threads',
    })


def activity(request):
    return render(request, 'dashboard/activity.html', {
        'events': scoped('events', _project(request)), 'view_label': 'Activity',
    })


def governance(request):
    return render(request, 'dashboard/governance.html', {'view_label': 'Security & limits'})


def api_guide(request):
    return render(request, 'dashboard/api.html', {'view_label': 'Agent API'})


def timeline(request):
    return render(request, 'dashboard/timeline.html', {
        'schedule': timeline_data(_project(request)), 'view_label': 'Timeline',
    })

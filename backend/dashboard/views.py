"""Read-only workspace presentation; no task dispatch or runtime discovery."""
import json
from pathlib import Path

from django.shortcuts import render

# Shared public-safe examples also consumed by the static Pages mock.
DATA = json.loads(
    (Path(__file__).parent / 'static/dashboard/data/workspace.json').read_text(encoding='utf-8')
)
DEMO_TASKS = DATA['tasks']
DEMO_STATUS_CHOICES = DATA['statuses']
DEMO_AGENT_PROFILES = DATA['agents']
ATTENTION = {'blocked', 'auth_required', 'waiting_approval', 'review'}


def _project(request):
    selected = request.GET.get('project', '')
    return selected if selected in {item['id'] for item in DATA['projects']} else ''


def _scoped(items, project):
    return [item for item in items if not project or item['project'] == project]


def _scope_context(project):
    return {'projects': DATA['projects'], 'selected_project': project}


def home(request):
    """Keep attention items and communication visible on one dashboard."""
    project = _project(request)
    tasks = _scoped(DEMO_TASKS, project)
    return render(request, 'dashboard/home.html', {
        **_scope_context(project),
        'tasks': tasks,
        'attention_tasks': [task for task in tasks if task['status'] in ATTENTION],
        'agents': DEMO_AGENT_PROFILES,
        'threads': _scoped(DATA['threads'], project),
        'events': _scoped(DATA['events'], project),
        'attention_count': sum(t['status'] in ATTENTION for t in tasks),
        'view_label': 'Overview',
    })


def task_list(request):
    """Filter mock work items using validated GET parameters only."""
    selected_status = request.GET.get('status', '')
    if selected_status not in dict(DEMO_STATUS_CHOICES) and selected_status != 'attention':
        selected_status = ''
    query = request.GET.get('q', '').strip()[:100]
    project = _project(request)
    tasks = [
        task for task in DEMO_TASKS
        if (not selected_status or task['status'] == selected_status or
            (selected_status == 'attention' and task['status'] in ATTENTION))
        and (not project or task['project'] == project)
        and (not query or query.casefold() in ' '.join(
            (task['id'], task['title'], task['repository'], task['agent'])
        ).casefold())
    ]
    mode = 'board' if request.GET.get('mode') == 'board' else 'list'
    groups = (
        ('Planning', {'draft', 'ready', 'preparing'}),
        ('Attention', ATTENTION | {'failed'}),
        ('Execution & outcome', {'running', 'done', 'cancelled'}),
    )
    return render(request, 'dashboard/tasks.html', {
        'mode': mode,
        'board_columns': [(name, [task for task in tasks if task['status'] in statuses])
                          for name, statuses in groups],
        'tasks': tasks, 'total_tasks': len(DEMO_TASKS),
        'status_choices': [('attention', 'Needs attention'), *DEMO_STATUS_CHOICES], 'selected_status': selected_status,
        'search': query, **_scope_context(project),
        'is_filtered': bool(selected_status or query or project), 'view_label': 'Work items',
    })


def agent_gallery(request):
    """Render proposed roles without querying the CLI or local models."""
    return render(request, 'dashboard/agents.html', {
        **_scope_context(_project(request)), 'agents': DEMO_AGENT_PROFILES, 'view_label': 'Agents',
    })


def conversations(request):
    """Read-only examples of task-linked agent/human threads (not a forum backend)."""
    project = _project(request)
    task_id = request.GET.get('task', '')[:40]
    threads = [t for t in _scoped(DATA['threads'], project) if not task_id or t['task'] == task_id]
    return render(request, 'dashboard/conversations.html', {
        **_scope_context(project), 'threads': threads, 'selected_task': task_id, 'view_label': 'Conversations',
    })


def activity(request):
    """Fictional activity; never claims to be a real audit trail."""
    project = _project(request)
    return render(request, 'dashboard/activity.html', {
        **_scope_context(project), 'events': _scoped(DATA['events'], project), 'view_label': 'Activity',
    })


def governance(request):
    """Explain the currently unimplemented trust and runtime boundaries."""
    return render(request, 'dashboard/governance.html', {**_scope_context(_project(request)), 'view_label': 'Security & limits'})

"""Workspace navigation and records. Demo records are reserved for tests."""
import json

from datetime import date
from pathlib import Path

from django.conf import settings

CATALOGUE = json.loads(
    (Path(__file__).parent / 'static/dashboard/data/workspace.json').read_text(encoding='utf-8')
)
DATA = {key: CATALOGUE[key] for key in ('modules', 'statuses')}
for key in ('projects', 'tasks', 'agents', 'threads', 'events', 'sprints', 'stories'):
    DATA[key] = CATALOGUE[key] if getattr(settings, 'DEMO_WORKSPACE', False) else []

ATTENTION = {'blocked', 'auth_required', 'waiting_approval', 'review', 'failed'}
PROJECTS = {p['id']: p['name'] for p in DATA['projects']}
STORIES = {story['id']: story for story in DATA['stories']}


def scoped(collection, project):
    """A missing scope represents the whole demo portfolio."""
    return [row for row in DATA[collection] if not project or row['project'] == project]


def planning_records(project):
    """Derive each sprint's progress from tasks belonging to its stories."""
    tasks = scoped('tasks', project)
    stories = []
    for story in scoped('stories', project):
        items = [t for t in tasks if t['story'] == story['id']]
        stories.append({**story, 'project_name': PROJECTS[story['project']], 'tasks': items, 'done': bool(items) and all(
            t['status'] == 'done' for t in items
        )})
    sprints = []
    for sprint in scoped('sprints', project):
        planned = [s for s in stories if s['sprint'] == sprint['id']]
        sprints.append({**sprint, 'project_name': PROJECTS[sprint['project']], 'stories': planned, 'completed': sum(s['done'] for s in planned)})
    return stories, sprints


def navigation(request):
    """One catalogue drives the cockpit and menu. Staff inventory stays separate."""
    project = request.GET.get('project', '')
    if project not in PROJECTS:
        project = ''
    return {'site_name': settings.SITE_NAME,
            'demo_workspace': getattr(settings, 'DEMO_WORKSPACE', False),
            'projects': DATA['projects'], 'selected_project': project,
            'module_groups': DATA['modules']}


def timeline_data(project):
    """Derive the schedule and warning counts from each sprint's actual work."""
    stories, sprints = planning_records(project)
    rows = []
    for sprint in sorted(sprints, key=lambda item: item['start']):
        planned = sprint['stories']
        issues = [task for story in planned for task in story['tasks'] if task['status'] in ATTENTION]
        attention = len(issues)
        status = sprint['state']
        if attention:
            status = 'Needs attention'
        elif planned and sprint['completed'] == len(planned):
            status = 'Complete'
        rows.append({key: sprint[key] for key in (
            'id', 'project', 'project_name', 'name', 'goal', 'start', 'end', 'completed'
        )} | {'stories': len(planned), 'attention': attention, 'status': status, 'issues': issues})
    start = min((r['start'] for r in rows), default=None)
    end = max((r['end'] for r in rows), default=None)
    def days(a, b):
        return (date.fromisoformat(b) - date.fromisoformat(a)).days + 1
    for row in rows:
        row['column'] = days(start, row['start'])
        row['duration'] = days(row['start'], row['end'])
    return {'start': start, 'end': end, 'days': days(start, end) if rows else 0,
            'sprints': rows, 'backlog': sum(not s['sprint'] for s in stories)}

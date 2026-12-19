"""Shared public demo records. This module never reads staff or runtime data."""
import json
from pathlib import Path

DATA = json.loads(
    (Path(__file__).parent / 'static/dashboard/data/workspace.json').read_text(encoding='utf-8')
)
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
    return {'projects': DATA['projects'], 'selected_project': project,
            'module_groups': DATA['modules']}

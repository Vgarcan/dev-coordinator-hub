"""Goals of a project: what the owner wants, how they will know it is done, and what agents receive of it."""
from django.db.models import Case, IntegerField, Q, Value, When

from .models import Criterion, Entry, Goal, Relay

LIMIT = 40  # Goals in one project.
CRITERIA = 12  # Criteria in one goal.
ORDER = Case(When(state='active', then=Value(0)), When(state='planned', then=Value(1)), When(state='done', then=Value(2)),
             default=Value(3), output_field=IntegerField())


def of(project):
    return Goal.objects.filter(project=project).prefetch_related('criteria').order_by(ORDER, 'position', 'pk')


def described(goal):
    """The goal as the agents of one request read it."""
    if not goal:
        return ''
    lines = [goal.title, *([f'Why: {" ".join(goal.why.split())[:800]}'] if goal.why else []), *(['Accepted when:'] if goal.total else [])]
    return '\n'.join([*lines, *(f'- {"(met) " if item.met else ""}{item.text}' for item in goal.criteria.all())])[:4000]


def overview(project):
    """Every goal in a line or two, so that the manager can say how things are going."""
    lines, size = [], 0
    for goal in of(project).exclude(state=Goal.State.DROPPED):
        missing = [item.text for item in goal.criteria.all() if not item.met]
        line = f'- {goal.title}: {goal.get_state_display().lower()}' + (f', {goal.met} of {goal.total} criteria met' if goal.total else '')
        if goal.state == Goal.State.ACTIVE and missing:
            line += '. Missing: ' + '; '.join(missing)
        size += len(line)
        if size > 3500:
            break
        lines.append(line[:900])
    return '\n'.join(lines)


def questions(project=None):
    """What still waits for the owner: what an agent asked, and what the project has open."""
    found = Entry.objects.select_related('project', 'relay').filter(kind=Entry.Kind.QUESTION, answer='').filter(
        Q(relay=None) | Q(relay__hold=Relay.Hold.QUESTION, relay__ended=False))
    return found.filter(project=project) if project else found.filter(project__enabled=True)


def fill(goal, texts):
    """Add criteria, without repeating the ones it has and up to the limit."""
    known = {item.text for item in goal.criteria.all()}
    new = [text for text in dict.fromkeys(' '.join(line.split())[:400] for line in texts) if text and text not in known]
    Criterion.objects.bulk_create(Criterion(goal=goal, text=text) for text in new[:CRITERIA - len(known)])
    return len(new) <= CRITERIA - len(known)

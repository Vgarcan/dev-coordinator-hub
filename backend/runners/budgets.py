"""The weekly budget of a project, in Office dollars. It starts again every Monday.

It is checked before each step starts, here and not by a model. The step at work can go over it, because what it costs
is only known when it ends. The maximum of each account is apart and always stays above.
"""
from datetime import datetime, time, timedelta
import re

from django.db.models import Count, Q, Sum
from django.utils import timezone
from django.utils.formats import date_format

from .models import Job, Project
from .prices import dollars

MOST = 1_000_000_000
NEAR = 80  # From this part on, in %, it is shown as nearly used.
BACK = 4  # Weeks to look at when choosing an amount.


def monday(weeks=0):
    today = timezone.localdate()
    return today - timedelta(days=today.weekday(), weeks=weeks)


def starts(day):
    return timezone.make_aware(datetime.combine(day, time.min))


def amount(words):
    """What a person types: 500k, 1.5M, 250,000. None when it is not an amount."""
    words = re.sub(r'\s|D\$', '', words, flags=re.I)
    if found := re.fullmatch(r'(\d{1,6}(?:[.,]\d{1,2})?)([km])', words, re.A | re.I):
        value = round(float(found[1].replace(',', '.')) * {'k': 1000, 'm': 1_000_000}[found[2].lower()])
    elif re.fullmatch(r'\d{1,12}|\d{1,3}([.,])\d{3}(?:\1\d{3})*', words, re.A):
        value = int(re.sub(r'\D', '', words))
    else:
        return None
    return value if 0 < value <= MOST else None


def typed(value):
    """The same amount as a person would write it, without losing anything."""
    for size, letter in ((1_000_000, 'M'), (1000, 'k')):
        if value and value >= size and value % (size // 100) == 0:
            return f'{value / size:.2f}'.rstrip('0').rstrip('.') + letter
    return str(value or '')


def of(projects):
    """What each project has spent since Monday and what it may spend."""
    projects, this = list(projects), monday()
    done = Job.objects.filter(project__in=projects, started__isnull=False, finished__gte=starts(this)).order_by()
    spent = {row['project']: row for row in done.values('project').annotate(total=Sum('cost', default=0), unknown=Count('pk', filter=Q(cost=None)))}
    renews, found = date_format(this + timedelta(days=7), 'l j M'), {}
    for project in projects:
        row = spent.get(project.pk, {'total': 0, 'unknown': 0})
        extra = project.extra if project.weekly and project.extra_week == this else 0
        top = project.weekly + extra if project.weekly else None
        percent = round(100 * row['total'] / top) if top else 0
        found[project.pk] = {
            'project': project, 'spent': row['total'], 'unknown': row['unknown'], 'weekly': project.weekly, 'extra': extra, 'top': top,
            'percent': percent, 'bar': min(100, percent), 'left': max(0, top - row['total']) if top else None, 'renews': renews,
            'over': bool(top) and row['total'] >= top, 'near': bool(top) and percent >= NEAR}
    return found


def over(projects):
    """The projects with nothing left for this week."""
    return [key for key, row in of(projects.filter(weekly__isnull=False)).items() if row['over']]


def why(project):
    """Why its work waits, in words, or nothing."""
    row = of([project])[project.pk] if project.weekly else None
    return (f'{project.title} has used {dollars(row["spent"])} of the {dollars(row["top"])} it had for this week. '
            f'It goes on by itself on {row["renews"]}, or when you add to it.') if row and row['over'] else ''


def before(project):
    """What it cost in each of the last complete weeks, newest first. It helps to choose an amount."""
    first = starts(monday(BACK))
    costs = [0] * BACK
    for finished, cost in project.jobs.filter(finished__gte=first, finished__lt=starts(monday()), cost__gt=0).order_by().values_list('finished', 'cost'):
        costs[(monday() - timezone.localdate(finished) - timedelta(days=1)).days // 7] += cost
    return {'most': max(costs), 'average': round(sum(costs) / BACK), 'weeks': BACK} if any(costs) else None


def give(key, value):
    """Add to this week only. What was added in another week does not count any more."""
    project = Project.objects.select_for_update().get(pk=key)
    this = monday()
    project.extra = min(MOST, (project.extra if project.extra_week == this else 0) + value) if value else 0
    project.extra_week = this if value else None
    project.save(update_fields=['extra', 'extra_week'])
    return project

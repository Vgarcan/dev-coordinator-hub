"""Where the work of the agents went, worked out from what each step reported. No model takes part in this.

Amounts are Office dollars, explained in prices.py.
"""
from datetime import datetime, time, timedelta
from math import sqrt
from statistics import median

from django.db.models import Sum
from django.utils import timezone
from django.utils.formats import date_format

from . import prices
from .models import WINDOWS, Job

PERIODS = {'7': '7 days', '30': '30 days', '90': '3 months'}
PLAN_DAYS = 60
ENOUGH = 10  # Points of a counter. Providers round them, so with fewer the result says little.


def week(jobs):
    """What was spent in the last seven days."""
    return jobs.order_by().filter(finished__gte=timezone.now() - timedelta(days=7)).aggregate(total=Sum('cost', default=0))['total']


def ran(jobs, since):
    return jobs.filter(started__isnull=False, finished__gte=since).order_by('finished')


def spread(rows, key, name=None):
    """Add up by one thing, most expensive first. The bar of the first one fills the line. What has no known price is left out."""
    found = {}
    for job in rows:
        if not job.cost:
            continue
        row = found.setdefault(key(job), {'name': (name or key)(job), 'cost': 0, 'steps': 0, 'job': job, 'family': prices.family(job.ran_on)})
        row['cost'] += job.cost
        row['steps'] += 1
    found = sorted(found.values(), key=lambda row: -row['cost'])
    for row in found:
        row['percent'] = round(100 * row['cost'] / found[0]['cost'], 1)
    return found


def round_up(value):
    """The first clean number that covers it, for the top of a chart."""
    size = 10 ** (len(str(int(value))) - 1)
    return next(int(size * step) for step in (1, 2, 4, 6, 8, 10) if size * step >= value) if value > 1 else 2


def chart(rows, first, today, weekly, height=150):
    """One column for each day or week, with the models one on top of another. Everything is measured here, in pixels."""
    step = 7 if weekly else 1
    days = [first + timedelta(days=number) for number in range(0, (today - first).days + 1, step)]
    columns = [{'when': ('Week of ' if weekly else '') + date_format(day, 'D j M' if not weekly else 'j M'),
                'label': date_format(day, 'D' if len(days) == 7 else 'j M'), 'total': 0, 'costs': {}} for day in days]
    names = {}
    for job in rows:
        if not job.cost:
            continue
        column, family = columns[(timezone.localdate(job.finished) - first).days // step], prices.family(job.ran_on)
        column['total'] += job.cost
        column['costs'][family] = column['costs'].get(family, 0) + job.cost
        names.setdefault(family, set()).add(prices.label(job.ran_on))
    top, every = round_up(max(column['total'] for column in columns)), max(1, round(len(days) / 3))
    names = {family: ' and '.join(sorted(found)) for family, found in names.items()}
    for number, column in enumerate(columns):
        # Labels count back from today, so the last one is always there. Three fit on the narrowest phone.
        column['show'] = len(days) == 7 or (len(days) - 1 - number) % every == 0
        column['parts'] = [{'name': names[family], 'family': family, 'cost': cost} for family, cost in sorted(column['costs'].items())]
        column['bars'], floor = [], height
        for part in column['parts']:
            tall = max(2, round(height * part['cost'] / top))
            gap = 2 if column['bars'] and tall > 4 else 0  # The background separates one model from the next.
            floor -= tall
            column['bars'].append({'family': part['family'], 'y': max(0, floor), 'height': tall - gap})
        if column['bars']:
            last = column['bars'][-1]
            last['square'] = {'y': last['y'] + 4, 'height': last['height'] - 4} if last['height'] > 8 else None
    return {'columns': columns, 'ticks': [top, top // 2, 0], 'height': height,
            'legend': [{'family': family, 'name': names[family]} for family in sorted(names)]}


def group(rows):
    """Steps that answered the same request, as one. The most expensive step says which model it was mostly done with."""
    found = {}
    for job in rows:
        found.setdefault(job.relay_id or job.pk, []).append(job)
    return [{'last': jobs[-1], 'cost': sum(job.cost or 0 for job in jobs), 'model': max(jobs, key=lambda job: job.cost or 0).ran_on,
             'seconds': sum((job.finished - job.started).total_seconds() for job in jobs), 'useful': jobs[-1].accepted} for jobs in found.values()]


def worth(requests):
    """What a useful answer cost, counting the ones that were not. Only what the owner marked says anything."""
    marked = [item for item in requests if item['useful'] is not None]
    useful = sum(item['useful'] for item in marked)
    return {'marked': len(marked), 'useful': useful, 'each': round(sum(item['cost'] for item in marked) / useful) if useful else None}


def models(requests):
    """Models side by side, from what they were given. The work differs, so this shows and does not judge."""
    found = {}
    for item in requests:
        found.setdefault(prices.label(item['model']), []).append(item)
    rows = [{'name': name, 'family': prices.family(items[0]['model']), 'requests': len(items), 'cost': round(sum(item['cost'] for item in items) / len(items)),
             'time': took(median(item['seconds'] for item in items)), **worth(items)} for name, items in found.items()]
    return sorted(rows, key=lambda row: -row['requests'])


def took(seconds):
    return f'{round(seconds)} s' if seconds < 100 else f'{round(seconds / 60)} min'


def plans():
    """What one point of each plan buys, by model: how far its counters moved against what the work cost at public prices.

    Providers publish prices and not how much each model takes from a plan, so this is our own figure. Each reading is
    rounded, but adding many up the rounding evens out: the error falls with the square root of the points seen.
    """
    found = {}
    rows = Job.objects.filter(plan__isnull=False, cost__gt=0, finished__gte=timezone.now() - timedelta(days=PLAN_DAYS))
    for account, model, plan, cost in rows.order_by().values_list('account', 'used_model', 'plan', 'cost'):
        for kind, (before, after) in plan.items():
            for name in ('', prices.label(model)):
                row = found.setdefault((account, kind), {}).setdefault(name, {'name': name, 'points': 0, 'cost': 0, 'steps': 0})
                row['points'] += after - before
                row['cost'] += cost
                row['steps'] += 1
    result = []
    for (account, kind), measured in sorted(found.items(), key=lambda item: (item[0][0], list(WINDOWS).index(item[0][1]))):
        for row in measured.values():
            row['known'] = row['points'] >= ENOUGH
            if row['known']:
                row |= {'point': round(row['cost'] / row['points']), 'whole': round(100 * row['cost'] / row['points']), 'margin': round(100 / sqrt(row['points']))}
        total = measured.pop('')
        known = sorted((row for row in measured.values() if row['known']), key=lambda row: -row['point'])
        result.append({'account': account, 'label': WINDOWS[kind], **total, 'models': known if len(measured) > 1 else [], 'enough': ENOUGH})
    return result


def report(jobs, period):
    """Everything the page shows for one period."""
    today, weekly = timezone.localdate(), period == '90'
    first = today - timedelta(days=int(period) - 1)
    first -= timedelta(days=first.weekday() if weekly else 0)
    rows = list(ran(jobs, timezone.make_aware(datetime.combine(first, time.min))).select_related('project').defer('result', 'instructions'))
    requests, kinds = group(rows), [0, 0, 0]
    priced = [item for item in requests if item['cost']]  # The rest would only make the averages look low.
    for job in rows:
        shares = prices.parts(job.ran_on, job.tokens_in, job.tokens_cached, job.tokens_out)
        if job.cost and shares and sum(shares):
            for place, share in enumerate(shares):
                kinds[place] += job.cost * share / sum(shares)
    total = sum(job.cost or 0 for job in rows)
    return {
        'total': total, 'steps': len(rows), 'requests': len(requests), 'average': round(total / len(priced)) if priced else None,
        'worth': worth(priced), 'chart': chart(rows, first, today, weekly) if total else None,
        'by_project': spread(rows, lambda job: job.project_id, lambda job: job.project.title),
        'by_agent': spread(rows, lambda job: (job.project_id, job.agent), lambda job: job.agent or 'No agent'),
        'by_model': spread(rows, lambda job: prices.label(job.ran_on)),
        'kinds': [{'name': name, 'text': text, 'cost': round(cost), 'percent': round(100 * cost / (sum(kinds) or 1))} for name, text, cost in zip(
            ('Reading', 'Reusing', 'Writing'), ('what they saw for the first time', 'what they had just read', 'their notes and answers'), kinds)],
        'lost': sum(job.cost or 0 for job in rows if job.state != Job.State.DONE), 'unknown': sum(job.cost is None for job in rows),
        'costliest': sorted(priced, key=lambda item: -item['cost'])[:5], 'models': models(priced),
    }

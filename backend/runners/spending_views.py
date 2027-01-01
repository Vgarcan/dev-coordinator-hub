"""The page that shows where the work went, and the mark that says whether an answer was worth it."""
from django.contrib.admin.views.decorators import staff_member_required
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_POST

from . import budgets, prices, spending, tabs
from .models import Account, Job
from .office import active_projects, scoped, selected
from .views import back


TABS = {'overview': 'Where it went', 'models': 'Compare', 'subscriptions': 'Subscriptions'}


@staff_member_required
def index(request):
    project, period, tab = selected(request), request.GET.get('period', ''), tabs.chosen(request, TABS)
    period = period if period in spending.PERIODS else '30'
    found = {'subscriptions': spending.subscriptions(period)} if tab == 'subscriptions' else {
        'report': spending.report(scoped(project), period, Account.objects.select_related('runner'), idle=not project)}
    if tab == 'overview':
        weeks = budgets.of([project] if project else active_projects()).values()
        found['weeks'] = sorted((row for row in weeks if row['top'] or row['spent']), key=lambda row: (-row['percent'], -row['spent']))
    return render(request, 'runners/spending.html', {
        **found, 'tab': tab, 'period': period, 'periods': spending.PERIODS.items(), 'as_of': prices.AS_OF, 'plan_days': spending.PLAN_DAYS,
        'tabs': tabs.row(request.path, TABS, tab, period=request.GET.get('period') and period, project=project and project.pk)})


@staff_member_required
@require_POST
def useful(request, key):
    """The owner says whether an answer was useful. Saying the same again takes the mark away."""
    item = get_object_or_404(Job.objects.exclude(kind=Job.Kind.CARD), pk=key, state=Job.State.DONE)
    said = request.POST.get('useful') == 'yes'
    Job.objects.filter(pk=key).update(accepted=None if item.accepted is said else said)
    return back(request, 'runners:relay' if item.relay_id else 'runners:job', item.relay_id or item.pk)

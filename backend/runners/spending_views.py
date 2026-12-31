"""The page that shows where the work went, and the mark that says whether an answer was worth it."""
from django.contrib.admin.views.decorators import staff_member_required
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_POST

from . import prices, spending
from .models import Job
from .office import scoped, selected
from .views import back


@staff_member_required
def index(request):
    project, period = selected(request), request.GET.get('period', '')
    period = period if period in spending.PERIODS else '30'
    return render(request, 'runners/spending.html', {
        'report': spending.report(scoped(project), period), 'plans': spending.plans(), 'period': period,
        'periods': spending.PERIODS.items(), 'as_of': prices.AS_OF, 'plan_days': spending.PLAN_DAYS})


@staff_member_required
@require_POST
def useful(request, key):
    """The owner says whether an answer was useful. Saying the same again takes the mark away."""
    item = get_object_or_404(Job.objects.exclude(kind=Job.Kind.CARD), pk=key, state=Job.State.DONE)
    said = request.POST.get('useful') == 'yes'
    Job.objects.filter(pk=key).update(accepted=None if item.accepted is said else said)
    return back(request, 'runners:relay' if item.relay_id else 'runners:job', item.relay_id or item.pk)

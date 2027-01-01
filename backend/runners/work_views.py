"""What an agent changed: accept it, discard it, and who may change things at all."""
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.views.decorators.http import require_POST

from . import works
from .confirm import unlocked
from .models import Agent, Relay, Work
from .settings_views import note
from .views import back


def decide(request, pk, choose):
    """Nobody can start in the thread while the owner decides, and two taps at the same time decide once."""
    with transaction.atomic():
        # The thread first: what an agent brings at this moment is read whole, or not at all.
        Relay.objects.select_for_update().get(pk=get_object_or_404(Work, pk=pk).relay_id)
        work = Work.objects.select_related('relay__project__runner').get(pk=pk)
        problem = 'An agent is still working on it. Wait until it ends.' if work.relay.last.is_open else choose(work)
    if problem:
        messages.error(request, problem)
    return work, not problem


@staff_member_required
@require_POST
def accept(request, pk):
    """One tap, because it can be undone. Its server joins exactly the change that was on the screen, or nothing."""
    def choose(work):
        project = work.relay.project
        if not work.complete:
            return 'It did not finish. Ask it to go on first.'
        if work.relay.unfinished:
            return 'The thread has not finished. Answer what it asks first.'
        if not project.usable or not works.possible(project):
            return 'This project cannot be changed from here now.'
        if request.POST.get('commit', '') != work.commit or not works.move(
                work, Work.State.READY, Work.State.AGREED, user=request.user.get_username(), problem=''):
            return 'That change is not the one you were looking at. Read it again.'
    works.settle()
    work, done = decide(request, pk, choose)
    if done:
        note(request, f'{work.relay.project.title}: accepted “{work.title}” ({work.commit[:7]}).')
    return back(request, 'runners:relay', work.relay_id)


@staff_member_required
@require_POST
def drop(request, pk):
    """Leave the project as it is. Git keeps the branch."""
    def choose(work):
        if not works.move(work, Work.State.READY, Work.State.DROPPED, user=request.user.get_username(), files=[], problem=''):
            return 'That cannot be discarded now.'
    work, done = decide(request, pk, choose)
    if done:
        note(request, f'{work.relay.project.title}: discarded “{work.title}”. It stays in the branch {work.branch}.')
    return back(request, 'runners:relay', work.relay_id)


@staff_member_required
@require_POST
def level(request, pk):
    """Let an agent change its copy of the project, which asks for the phone code, or only read again, which never does."""
    agent = get_object_or_404(Agent.objects.select_related('project__runner'), pk=pk)
    wanted, place = request.POST.get('level'), reverse('runners:agent', args=[pk]) + '#level'
    if wanted == Agent.Level.READS:
        Agent.objects.filter(pk=pk).update(level=wanted)
        note(request, f'{agent.name} only reads now.')
    elif wanted != Agent.Level.WORKS or not agent.project or agent.post == Agent.Post.MANAGER or not works.possible(agent.project):
        messages.error(request, 'That agent cannot work in that project.')
    elif not unlocked(request):
        messages.error(request, 'Type the code from your phone first to give that permission.')
    else:
        Agent.objects.filter(pk=pk).update(level=wanted)
        note(request, f'{agent.name} may now work on {agent.project.title}, in branches of its own.')
    return redirect(place)

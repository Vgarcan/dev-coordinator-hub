"""Agents: a role with its account, model, effort and instructions. What each one may do is in work_views.py."""
from django import forms
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.db import transaction
from django.db.models import F, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from . import faces, works
from .confirm import SECONDS, unlocked
from .models import Account, Agent, Job, Photo, Project
from .office import active_projects, scoped, selected, team, week_total, with_usage
from .roles import ROLES, model_for, same_kind
from .settings_views import MODEL, back, model_choices, note
from .tabs import project_page


def name_taken(name, project, but=None):
    """Names repeat between projects, but not where both agents could be chosen."""
    others = Agent.objects.filter(name=name).exclude(pk=but)
    return (others.filter(Q(project=project) | Q(project=None)) if project else others).exists()


class AgentForm(forms.ModelForm):
    class Meta:
        model = Agent
        fields = ['name', 'project', 'post', 'purpose', 'role', 'account', 'model', 'effort', 'instructions']
        labels = {'name': 'Name', 'post': 'Position', 'purpose': 'Takes care of', 'project': 'Works on', 'role': 'Best at', 'account': 'Account', 'model': 'Model', 'effort': 'Effort',
                  'instructions': 'Instructions'}
        widgets = {'instructions': forms.Textarea(attrs={
            'rows': 6, 'placeholder': 'Example: you review security. Look for keys, permissions and unvalidated input.'}),
            'model': forms.TextInput(attrs={'list': 'models', 'autocomplete': 'off',
                                            'placeholder': 'The account\'s'})}
        error_messages = {'name': {'required': 'Give it a name.'},
                          'account': {'required': 'Choose an account.'}}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.initial_project = self.instance.project
        self.fields['account'].queryset = Account.objects.select_related('runner')
        self.fields['effort'].choices = [('', 'The provider\'s'), *self.fields['effort'].choices[1:]]
        self.fields['account'].empty_label = 'Choose an account'
        # Keep the agent's own project in the list, also when it is disabled.
        self.fields['project'].queryset = Project.objects.filter(
            Q(pk__in=active_projects()) | Q(pk=self.instance.project_id)).select_related('runner')
        self.fields['project'].empty_label = 'Every project'
        self.fields['post'].choices = [('', 'Agent you call yourself'), *self.fields['post'].choices[1:]]
        self.fields['role'].choices = [('', 'Anything'), *self.fields['role'].choices[1:]]

    def clean_name(self):
        name = ' '.join(self.cleaned_data['name'].split())
        if not name.isprintable():
            raise forms.ValidationError('Use only text in the name.')
        return name

    def clean_model(self):
        model = self.cleaned_data['model'].strip()
        if model and not MODEL.fullmatch(model):
            raise forms.ValidationError('That model name is not valid.')
        return model

    def clean(self):
        data = super().clean()
        project, account, name = data.get('project'), data.get('account'), data.get('name')
        if data.get('post') and not project:
            self.add_error('project', 'A project manager or a department belongs to one project.')
        if data.get('post') == Agent.Post.HEAD and not data.get('purpose'):
            self.add_error('purpose', 'Say what it takes care of. The project manager uses it to choose.')
        if data.get('post') == Agent.Post.MANAGER and project and project.agents.filter(post=Agent.Post.MANAGER).exclude(pk=self.instance.pk).exists():
            self.add_error('post', f'{project.title} already has a project manager.')
        if self.instance.level == Agent.Level.WORKS and (project != self.initial_project or data.get('post') == Agent.Post.MANAGER):
            self.instance.level = Agent.Level.READS  # That permission was for its work in that project.
        if project and account and account.runner_id != project.runner_id:
            self.add_error('account', f'That account is on another server. {project.title} is on {project.runner}.')
        if name and 'project' in data and name_taken(name, project, self.instance.pk):
            self.add_error('name', 'An agent with that name already exists there.')
        return data


@staff_member_required
def index(request):
    project = selected(request)
    jobs = scoped(project)
    agents = with_usage(team(project).select_related('account__runner', 'project').order_by(F('project__key').asc(nulls_last=True), 'name'), jobs)
    return render(request, 'runners/agents.html', {
        'agents': agents, 'week': week_total(jobs), 'accounts': Account.objects.exists()})


@staff_member_required
@require_POST
def add_team(request, pk):
    """Create the chosen templates in one project, each with the model its work needs."""
    project = get_object_or_404(Project.objects.select_related('runner'), pk=pk)
    number = request.POST.get('account', '')
    account = Account.objects.filter(runner=project.runner_id, pk=number).first() if number.isascii() and number.isdigit() else None
    chosen = [key for key in ROLES if key in request.POST.getlist('role')]
    if not account or not chosen:
        messages.error(request, 'Choose an account and at least one agent.')
        return redirect(project_page(pk, 'team'))
    added = []
    for key in chosen:
        role = ROLES[key]
        if project.agents.filter(role=key).exists() or name_taken(role.title, project):
            continue
        Agent.objects.create(project=project, role=key, name=role.title, account=account, effort=role.effort,
                             model=model_for(role, account), instructions=role.instructions)
        added.append(role.title)
    if added:
        note(request, f'Added to the team of {project.title}: {", ".join(added)}.')
    else:
        messages.error(request, 'Those agents are already there.')
    return redirect(project_page(pk, 'team'))


@staff_member_required
@require_POST
def move(request, pk):
    """Give the agents of one account to another on the same server: all of them or one project's."""
    source = get_object_or_404(Account.objects.select_related('runner'), pk=pk)
    number, where = request.POST.get('to', ''), request.POST.get('project', '')
    target = source.runner.accounts.exclude(pk=pk).filter(pk=number).first() if number.isascii() and number.isdigit() else None
    agents = source.agents.select_related('project')
    if where:
        agents = agents.filter(project=int(where) if where.isascii() and where.isdigit() else None)
    agents = list(agents)
    if not target or not agents:
        messages.error(request, 'Choose another account and at least one agent.')
        return back('accounts')
    with transaction.atomic():
        for agent in agents:
            agent.model = same_kind(agent.model, source, target)
            agent.account = target
            agent.save(update_fields=['account', 'model'])
    note(request, f'Now on the {target.name} account: ' + ', '.join(
        f'{agent.name} ({agent.project.title if agent.project else "every project"})' for agent in agents) + '.')
    return back('accounts')


@staff_member_required
def edit(request, pk=None):
    agent = get_object_or_404(Agent, pk=pk) if pk else None
    form = AgentForm(request.POST or None, instance=agent, label_suffix='',
                     initial={} if agent else {'project': getattr(selected(request), 'pk', ''), 'post': request.GET.get('post', '')[:10],
                                                'account': request.GET.get('account', '')[:10]})
    if request.method == 'POST' and form.is_valid():
        saved = form.save()
        note(request, f'Agent {saved.name} {"updated" if pk else "created"}.')
        return redirect('runners:agents')
    if agent:
        with_usage([agent], Job.objects.all())
    return render(request, 'runners/agent_form.html', {
        'form': form, 'agent': agent, 'models': model_choices(), 'unlocked': unlocked(request), 'unlock_minutes': SECONDS // 60,
        'can_work': bool(agent and agent.project and works.possible(agent.project)), 'has_photo': bool(agent) and Photo.objects.filter(agent=agent).exists(),
    })


@staff_member_required
def photo(request, pk):
    """The picture itself. Sending the form changes it or takes it away."""
    agent = get_object_or_404(Agent, pk=pk)
    if request.method != 'POST':
        found = get_object_or_404(Photo, agent=agent)
        return HttpResponse(bytes(found.image), content_type='image/jpeg')
    if 'remove' in request.POST:
        Photo.objects.filter(agent=agent).delete()
        note(request, f'Photo of {agent.name} removed.')
    elif 'photo' not in request.FILES:
        messages.error(request, 'Choose a picture first.')
    else:
        try:
            faces.save(agent, request.FILES['photo'])
            note(request, f'Photo of {agent.name} changed.')
        except faces.PhotoError as error:
            messages.error(request, str(error))
    return redirect(reverse('runners:agent', args=[pk]) + '#photo')


@staff_member_required
@require_POST
def delete(request, pk):
    agent = get_object_or_404(Agent, pk=pk)
    agent.delete()
    note(request, f'Agent {agent.name} deleted. Its work is kept.')
    return redirect('runners:agents')

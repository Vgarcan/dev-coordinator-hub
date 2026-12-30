"""Agents: a name, an account, a model and instructions. Every agent only reads for now."""
from django import forms
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .models import Account, Agent, Job
from .settings_views import MODEL, model_choices, note


class AgentForm(forms.ModelForm):
    class Meta:
        model = Agent
        fields = ['name', 'account', 'model', 'effort', 'instructions']
        labels = {'name': 'Name', 'account': 'Account', 'model': 'Model', 'effort': 'Effort',
                  'instructions': 'Instructions'}
        widgets = {'instructions': forms.Textarea(attrs={
            'rows': 6, 'placeholder': 'Example: you review security. Look for keys, permissions and unvalidated input.'}),
            'model': forms.TextInput(attrs={'list': 'models', 'autocomplete': 'off',
                                            'placeholder': 'The account\'s'})}
        error_messages = {'name': {'unique': 'An agent with that name already exists.', 'required': 'Give it a name.'},
                          'account': {'required': 'Choose an account.'}}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['account'].queryset = Account.objects.select_related('runner')
        self.fields['effort'].choices = [('', 'The provider\'s'), *self.fields['effort'].choices[1:]]
        self.fields['account'].empty_label = 'Choose an account'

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


@staff_member_required
def index(request):
    return render(request, 'runners/agents.html', {
        'agents': Agent.objects.select_related('account__runner'), 'accounts': Account.objects.exists(),
        'working': set(Job.objects.filter(state=Job.State.RUNNING).values_list('agent', flat=True)),
    })


@staff_member_required
def edit(request, pk=None):
    agent = get_object_or_404(Agent, pk=pk) if pk else None
    form = AgentForm(request.POST or None, instance=agent, label_suffix='')
    if request.method == 'POST' and form.is_valid():
        saved = form.save()
        note(request, f'Agent {saved.name} {"updated" if pk else "created"}.')
        return redirect('runners:agents')
    return render(request, 'runners/agent_form.html', {
        'form': form, 'agent': agent, 'models': model_choices(),
    })


@staff_member_required
@require_POST
def delete(request, pk):
    agent = get_object_or_404(Agent, pk=pk)
    agent.delete()
    note(request, f'Agent {agent.name} deleted. Its work is kept.')
    return redirect('runners:agents')

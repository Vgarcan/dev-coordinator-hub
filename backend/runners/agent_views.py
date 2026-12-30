"""Agents: a name, an account, a model and instructions. Every agent only reads for now."""
from django import forms
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .models import Account, Agent
from .settings_views import MODEL, model_choices, note


class AgentForm(forms.ModelForm):
    class Meta:
        model = Agent
        fields = ['name', 'account', 'model', 'effort', 'instructions']
        labels = {'name': 'Nombre', 'account': 'Cuenta', 'model': 'Modelo', 'effort': 'Esfuerzo',
                  'instructions': 'Instrucciones'}
        widgets = {'instructions': forms.Textarea(attrs={
            'rows': 6, 'placeholder': 'Ejemplo: eres quien revisa la seguridad. Busca claves, permisos y entradas sin validar.'}),
            'model': forms.TextInput(attrs={'list': 'models', 'autocomplete': 'off',
                                            'placeholder': 'El de la cuenta'})}
        error_messages = {'name': {'unique': 'Ya hay un agente con ese nombre.', 'required': 'Ponle un nombre.'},
                          'account': {'required': 'Elige una cuenta.'}}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['account'].queryset = Account.objects.select_related('runner')
        self.fields['effort'].choices = [('', 'El del proveedor'), *self.fields['effort'].choices[1:]]
        self.fields['account'].empty_label = 'Elige una cuenta'

    def clean_name(self):
        name = ' '.join(self.cleaned_data['name'].split())
        if not name.isprintable():
            raise forms.ValidationError('Usa solo texto en el nombre.')
        return name

    def clean_model(self):
        model = self.cleaned_data['model'].strip()
        if model and not MODEL.fullmatch(model):
            raise forms.ValidationError('Ese nombre de modelo no es válido.')
        return model


@staff_member_required
def index(request):
    return render(request, 'runners/agents.html', {
        'agents': Agent.objects.select_related('account__runner'), 'view_label': 'Agentes',
        'accounts': Account.objects.exists(),
    })


@staff_member_required
def edit(request, pk=None):
    agent = get_object_or_404(Agent, pk=pk) if pk else None
    form = AgentForm(request.POST or None, instance=agent, label_suffix='')
    if request.method == 'POST' and form.is_valid():
        saved = form.save()
        note(request, f'Agente {saved.name} {"cambiado" if pk else "creado"}.')
        return redirect('runners:agents')
    return render(request, 'runners/agent_form.html', {
        'form': form, 'agent': agent, 'models': model_choices(),
        'view_label': agent.name if agent else 'Nuevo agente',
    })


@staff_member_required
@require_POST
def delete(request, pk):
    agent = get_object_or_404(Agent, pk=pk)
    agent.delete()
    note(request, f'Agente {agent.name} borrado. Sus trabajos se conservan.')
    return redirect('runners:agents')

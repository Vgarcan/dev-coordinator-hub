"""URL routes owned by the dashboard application."""

from django.urls import path

from . import agent_api, evidence, lab, views


app_name = 'dashboard'

urlpatterns = [
    path('private/integration-lab/', lab.staff_lab, name='lab'),
    path('api/v1/projects/<slug:project>/jobs/', lab.queue, name='lab-queue'),
    path('api/v1/projects/<slug:project>/jobs/<uuid:key>/', lab.detail, name='lab-job'),
    path('api/v1/projects/<slug:project>/jobs/<uuid:key>/claim/', lab.claim, name='lab-claim'),
    path('api/v1/projects/<slug:project>/jobs/<uuid:key>/complete/', lab.complete, name='lab-complete'),
    path('api/v1/projects/<slug:project>/stories/<slug:story>/evidence/', evidence.collection, name='story-evidence'),
    path('api/v1/projects/<slug:project>/threads/<slug:thread>/messages/<int:reply_id>/evidence/',
         evidence.collection, name='reply-evidence'),
    path('api/v1/projects/<slug:project>/evidence/<uuid:key>/', evidence.image, name='evidence-image'),
    path('private/projects/<slug:project>/stories/<slug:story>/evidence/', evidence.staff_gallery, name='staff-evidence'),
    path('private/projects/<slug:project>/evidence/<uuid:key>/', evidence.staff_image, name='staff-evidence-image'),
    path('api/v1/projects/<slug:project>/', agent_api.context, name='agent-context'),
    path('api/v1/projects/<slug:project>/threads/<slug:thread>/messages/',
         agent_api.messages, name='agent-messages'),
    path('', views.home, name='home'),
    path('projects/', views.planning, {'section': 'projects'}, name='projects'),
    path('stories/', views.planning, {'section': 'stories'}, name='stories'),
    path('timeline/', views.timeline, name='timeline'),
    path('sprints/', views.planning, {'section': 'sprints'}, name='sprints'),
    path('agent-api/', views.api_guide, name='api'),
    # Public-safe presentation only; never dispatches or approves work.
    path('tasks/', views.task_list, name='tasks'),
    # Fictional capability catalogue; no CLI or local LLM is queried.
    path('agents/', views.agent_gallery, name='agents'),
    path('conversations/', views.conversations, name='conversations'),
    path('activity/', views.activity, name='activity'),
    path('governance/', views.governance, name='governance'),
]

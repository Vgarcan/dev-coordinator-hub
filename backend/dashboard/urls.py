"""URL routes owned by the dashboard application."""

from django.urls import path

from . import agent_api, views


app_name = 'dashboard'

urlpatterns = [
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

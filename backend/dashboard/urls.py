"""URL routes owned by the dashboard application."""

from django.urls import path
from django.views.generic import RedirectView

from . import agent_api, evidence, views


app_name = 'dashboard'

urlpatterns = [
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
    path('tasks/', views.task_list, name='tasks'),
    path('conversations/', views.conversations, name='conversations'),
    path('activity/', views.activity, name='activity'),
    path('stories/', views.planning, {'section': 'stories'}, name='stories'),
    path('sprints/', views.planning, {'section': 'sprints'}, name='sprints'),
    path('timeline/', views.timeline, name='timeline'),
    path('agent-api/', views.api_guide, name='api'),
    path('governance/', views.governance, name='governance'),
    # The real lists live with the servers and accounts they depend on.
    path('projects/', RedirectView.as_view(pattern_name='runners:index')),
    path('agents/', RedirectView.as_view(pattern_name='runners:agents')),
]

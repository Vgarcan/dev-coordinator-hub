"""URL routes owned by the dashboard application."""

from django.urls import path
from django.views.generic import RedirectView

from . import views


app_name = 'dashboard'

urlpatterns = [
    path('', views.home, name='home'),
    path('choose/', views.choose, name='choose'),
    path('tasks/', views.task_list, name='tasks'),
    path('conversations/', views.conversations, name='conversations'),
    path('activity/', views.activity, name='activity'),
    path('governance/', views.governance, name='governance'),
    # The real lists live with the servers and accounts they depend on.
    path('goals/', RedirectView.as_view(pattern_name='runners:goals')),
    path('projects/', RedirectView.as_view(pattern_name='runners:index')),
    path('agents/', RedirectView.as_view(pattern_name='runners:agents')),
]

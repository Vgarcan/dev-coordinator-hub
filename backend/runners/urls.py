from django.urls import path

from . import agent_views, desk_views, settings_views, views

app_name = 'runners'

urlpatterns = [
    path('', views.index, name='index'),
    path('projects/<int:pk>/', views.project, name='project'),
    path('projects/<int:pk>/history/', views.history, name='history'),
    path('projects/<int:pk>/team/', agent_views.add_team, name='team'),
    path('projects/<int:pk>/request/', views.request_job, name='request'),
    path('projects/<int:pk>/office/', desk_views.set_up, name='set-up'),
    path('projects/<int:pk>/talk/', desk_views.talk, name='talk'),
    path('projects/<int:pk>/limits/', desk_views.limits, name='limits'),
    path('questions/<int:pk>/', desk_views.answer, name='answer'),
    path('notebook/<int:pk>/forget/', desk_views.forget, name='forget'),
    path('relays/<uuid:key>/', views.relay, name='relay'),
    path('relays/<uuid:key>/comment/', desk_views.comment, name='comment'),
    path('relays/<uuid:key>/continue/', views.continue_relay, name='relay-continue'),
    path('relays/<uuid:key>/end/', views.end_relay, name='relay-end'),
    path('jobs/<uuid:key>/', views.job, name='job'),
    path('jobs/<uuid:key>/cancel/', views.cancel, name='cancel'),
    path('jobs/<uuid:key>/review/', views.review, name='review'),
    path('agents/', agent_views.index, name='agents'),
    path('agents/new/', agent_views.edit, name='agent-new'),
    path('agents/<int:pk>/', agent_views.edit, name='agent'),
    path('agents/<int:pk>/delete/', agent_views.delete, name='agent-delete'),
    path('settings/', settings_views.index, name='settings'),
    path('settings/confirm/', settings_views.confirm, name='confirm'),
    path('settings/pair/', settings_views.open_pairing, name='pair'),
    path('settings/pair/code/', settings_views.finish_pairing, name='pair-code'),
    path('settings/servers/<int:pk>/', settings_views.update_runner, name='runner'),
    path('settings/servers/<int:pk>/revoke/', settings_views.revoke, name='revoke'),
    path('settings/projects/<int:pk>/enable/', settings_views.enable_project, name='enable'),
    path('settings/projects/<int:pk>/disable/', settings_views.disable_project, name='disable'),
    path('settings/accounts/', settings_views.add_account, name='account-add'),
    path('settings/accounts/<int:pk>/', settings_views.update_account, name='account'),
    path('settings/accounts/<int:pk>/delete/', settings_views.delete_account, name='account-delete'),
    path('settings/accounts/<int:pk>/sign-in/', settings_views.sign_in, name='sign-in'),
]

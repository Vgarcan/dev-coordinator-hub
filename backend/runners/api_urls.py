from django.urls import path

from . import api

app_name = 'runner_api'

urlpatterns = [
    path('hello/', api.hello, name='hello'),
    path('sync/', api.sync, name='sync'),
    path('claim/', api.claim, name='claim'),
    path('jobs/<uuid:key>/events/', api.events, name='events'),
    path('jobs/<uuid:key>/finish/', api.finish, name='finish'),
]

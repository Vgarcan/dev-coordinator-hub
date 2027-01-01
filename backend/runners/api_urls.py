from django.urls import path

from . import api

app_name = 'runner_api'

urlpatterns = [
    path('pair/', api.pair, name='pair'),
    path('hello/', api.hello, name='hello'),
    path('sync/', api.sync, name='sync'),
    path('history/', api.history, name='history'),
    path('folders/', api.folders, name='folders'),
    path('programs/', api.programs, name='programs'),
    path('files/', api.read_file, name='files'),
    path('undo/', api.undo, name='undo'),
    path('sends/', api.sends, name='sends'),
    path('keys/', api.keep_key, name='keys'),
    path('checks/', api.checked, name='checks'),
    path('joins/', api.joins, name='joins'),
    path('sign-in/', api.sign_in, name='sign-in'),
    path('claim/', api.claim, name='claim'),
    path('jobs/<uuid:key>/events/', api.events, name='events'),
    path('jobs/<uuid:key>/pictures/<int:pk>/', api.picture, name='picture'),
    path('jobs/<uuid:key>/shown/', api.shown, name='shown'),
    path('jobs/<uuid:key>/hold/', api.hold, name='hold'),
    path('jobs/<uuid:key>/finish/', api.finish, name='finish'),
]

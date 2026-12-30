from django.urls import path

from . import views

app_name = 'runners'

urlpatterns = [
    path('', views.index, name='index'),
    path('add/', views.add, name='add'),
    path('<int:pk>/token/', views.new_token, name='token'),
    path('<int:pk>/revoke/', views.revoke, name='revoke'),
    path('projects/<int:pk>/', views.project, name='project'),
    path('projects/<int:pk>/card/', views.request_card, name='card'),
    path('jobs/<uuid:key>/', views.job, name='job'),
    path('jobs/<uuid:key>/cancel/', views.cancel, name='cancel'),
    path('jobs/<uuid:key>/review/', views.review, name='review'),
]

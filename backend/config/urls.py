"""
URL configuration for config project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from allauth.account.views import LoginView, LogoutView
from allauth.mfa.base.views import authenticate
from django.views.generic import RedirectView
from django.contrib import admin
from django.urls import include, path

from runners.alert_views import worker as alert_worker

urlpatterns = [
    path("accounts/login/", LoginView.as_view(), name="account_login"),
    path("accounts/logout/", LogoutView.as_view(), name="account_logout"),
    path("accounts/code/", authenticate, name="mfa_authenticate"),
    path("admin/login/", RedirectView.as_view(pattern_name="account_login")),
    path('admin/', admin.site.urls),
    # Staff-only inventory. This route cannot dispatch work to agents.
    path('repositories/', include('repositories.urls')),
    path('runner/v1/', include('runners.api_urls')),
    path('runners/', include('runners.urls')),
    path('sw.js', alert_worker, name='alert-worker'),
    # App routing lives with its app, keeping the generated project URLconf simple.
    path('', include('dashboard.urls')),
]

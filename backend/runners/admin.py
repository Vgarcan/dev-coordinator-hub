from django.contrib import admin

from .models import Job, Project, Runner

admin.site.register([Runner, Project, Job])

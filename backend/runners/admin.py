from django.contrib import admin

from .models import Account, Agent, Change, Job, Project, Runner

admin.site.register([Runner, Account, Agent, Project, Job])


@admin.register(Change)
class ChangeAdmin(admin.ModelAdmin):
    """The register is only useful if nobody edits it from here."""
    list_display = ['created', 'user', 'text']

    def has_add_permission(self, request):
        return False

    has_change_permission = has_delete_permission = lambda self, request, obj=None: False

from django.contrib import admin

from .models import Trace


@admin.register(Trace)
class TraceAdmin(admin.ModelAdmin):
    list_display = ('started_at', 'feature', 'source', 'outcome', 'reason', 'duration_ms', 'model_calls')
    list_filter = ('feature', 'source', 'outcome')
    date_hierarchy = 'started_at'

    # A log: nobody writes it by hand.
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

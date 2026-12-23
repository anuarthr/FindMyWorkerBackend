from django.contrib import admin

from .models import ModelCall


@admin.register(ModelCall)
class ModelCallAdmin(admin.ModelAdmin):
    list_display = ('started_at', 'route', 'deployment', 'attempt', 'outcome', 'http_status', 'latency_ms', 'input_tokens', 'output_tokens')
    list_filter = ('route', 'deployment', 'outcome')
    date_hierarchy = 'started_at'

    # A log: nobody writes it by hand.
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

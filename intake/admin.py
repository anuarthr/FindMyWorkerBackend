from django.contrib import admin

from .models import IntakeLog


@admin.register(IntakeLog)
class IntakeLogAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'source', 'fallback_reason', 'model', 'profession', 'urgency', 'in_scope', 'blocked_sentences', 'latency_ms')
    list_filter = ('source', 'fallback_reason', 'profession', 'urgency', 'in_scope')
    date_hierarchy = 'created_at'

    # A log: nobody writes it by hand.
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

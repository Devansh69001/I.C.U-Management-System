from django.contrib import admin

from .models import Alert, AlertEvent


class AlertEventInline(admin.TabularInline):
    model = AlertEvent
    extra = 0
    readonly_fields = ('event_type', 'message', 'actor', 'observation', 'created_at')
    can_delete = False


@admin.register(Alert)
class AlertAdmin(admin.ModelAdmin):
    list_display = ('id', 'patient', 'severity', 'rule_key', 'measured_value', 'state', 'triggered_at')
    list_filter = ('severity', 'state', 'kind')
    search_fields = ('patient__first_name', 'patient__last_name', 'patient__patient_id', 'rule_key')
    inlines = [AlertEventInline]

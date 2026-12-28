from django.conf import settings
from django.db import models
from django.utils import timezone

from patients.models import Patient


class Alert(models.Model):
    """A monitoring alert raised by the early-warning engine (monitoring/engine.py).

    Lifecycle: open -> acknowledged -> resolved. One unresolved alert exists per
    (patient, rule_key); repeated breaches update it instead of creating duplicates.
    A severity escalation (warning -> critical) re-opens an acknowledged alert and
    produces a new notification.
    """

    STATUS_CHOICES = [
        ('stable', 'Stable'),
        ('warning', 'Warning'),
        ('critical', 'Critical'),
    ]
    SEVERITY_CHOICES = [
        ('warning', 'Warning'),
        ('critical', 'High priority'),
    ]
    STATE_OPEN = 'open'
    STATE_ACKNOWLEDGED = 'acknowledged'
    STATE_RESOLVED = 'resolved'
    STATE_CHOICES = [
        (STATE_OPEN, 'Open'),
        (STATE_ACKNOWLEDGED, 'Acknowledged'),
        (STATE_RESOLVED, 'Resolved'),
    ]
    UNRESOLVED_STATES = (STATE_OPEN, STATE_ACKNOWLEDGED)
    KIND_THRESHOLD = 'threshold'
    KIND_TREND = 'trend'
    KIND_CHOICES = [(KIND_THRESHOLD, 'Threshold breach'), (KIND_TREND, 'Worsening trend')]

    patient = models.ForeignKey(Patient, on_delete=models.CASCADE)
    # Legacy fields (kept for compatibility; recovery_status mirrors severity).
    recovery_status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='warning')
    bp = models.CharField(max_length=8, blank=True)  # e.g., "120/80"
    oxygen = models.IntegerField(blank=True, null=True)
    other_vitals = models.CharField(max_length=128, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    # Early-warning engine fields
    rule_key = models.CharField(max_length=50, blank=True, db_index=True,
                                help_text='Stable identifier of the rule, e.g. spo2_low or hr_trend_up')
    kind = models.CharField(max_length=20, choices=KIND_CHOICES, default=KIND_THRESHOLD)
    severity = models.CharField(max_length=20, choices=SEVERITY_CHOICES, default='warning', db_index=True)
    parameter = models.CharField(max_length=50, blank=True, help_text='Measurement that triggered the alert')
    measured_value = models.CharField(max_length=50, blank=True)
    threshold = models.CharField(max_length=100, blank=True, help_text='Configured limit that was crossed')
    reason = models.TextField(blank=True, help_text='Human-readable explanation')
    observation = models.ForeignKey('patients.VitalReading', on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='alerts', help_text='Observation that (last) triggered the alert')
    observed_at = models.DateTimeField(null=True, blank=True)
    evaluated_at = models.DateTimeField(null=True, blank=True)
    triggered_at = models.DateTimeField(null=True, blank=True, db_index=True,
                                        help_text='When this alert was raised or last escalated (drives notifications)')
    occurrence_count = models.PositiveIntegerField(default=1)
    condition_active = models.BooleanField(default=True,
                                           help_text='False once the latest observation no longer meets the rule')

    state = models.CharField(max_length=20, choices=STATE_CHOICES, default=STATE_OPEN, db_index=True)
    acknowledged_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                        blank=True, related_name='acknowledged_alerts')
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    resolved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                    blank=True, related_name='resolved_alerts')
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolution_note = models.CharField(max_length=255, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-triggered_at', '-created_at']
        indexes = [models.Index(fields=['patient', 'rule_key', 'state'])]

    def __str__(self):
        label = self.get_severity_display() if self.rule_key else self.get_recovery_status_display()
        return f"Alert: {self.patient} - {label}"

    @property
    def is_unresolved(self):
        return self.state in self.UNRESOLVED_STATES

    @property
    def notification_token(self):
        """Changes only when the alert is new, escalates or returns after recovery (each resets
        triggered_at); the browser plays sound once per token."""
        raised = int(self.triggered_at.timestamp()) if self.triggered_at else 0
        return f"{self.pk}:{self.severity}:{raised}"

    def log(self, event_type, message='', actor=None, observation=None, at=None):
        """Append an audit event. `at` is the evaluation time for engine events (so replayed /
        back-filled observations are audited at the time they were evaluated); defaults to now."""
        return AlertEvent.objects.create(alert=self, event_type=event_type, message=message,
                                         actor=actor, observation=observation, created_at=at or timezone.now())

    def acknowledge(self, user, note=''):
        if self.state != self.STATE_OPEN:
            return False
        self.state = self.STATE_ACKNOWLEDGED
        self.acknowledged_by = user
        self.acknowledged_at = timezone.now()
        self.save(update_fields=['state', 'acknowledged_by', 'acknowledged_at', 'updated_at'])
        self.log(AlertEvent.ACKNOWLEDGED, note or 'Alert acknowledged', actor=user)
        return True

    def resolve(self, user, note=''):
        if self.state == self.STATE_RESOLVED:
            return False
        now = timezone.now()
        if self.acknowledged_at is None:
            self.acknowledged_by, self.acknowledged_at = user, now
        self.state = self.STATE_RESOLVED
        self.resolved_by = user
        self.resolved_at = now
        self.resolution_note = (note or '')[:255]
        self.save(update_fields=['state', 'acknowledged_by', 'acknowledged_at', 'resolved_by',
                                 'resolved_at', 'resolution_note', 'updated_at'])
        self.log(AlertEvent.RESOLVED, note or 'Alert resolved', actor=user)
        return True


class AlertEvent(models.Model):
    """Audit trail for an alert (creation, repeats, escalation, acknowledgment, resolution)."""

    CREATED = 'created'
    REPEATED = 'repeated'
    ESCALATED = 'escalated'
    REOPENED = 'reopened'
    CLEARED = 'condition_cleared'
    ACKNOWLEDGED = 'acknowledged'
    RESOLVED = 'resolved'
    EVENT_CHOICES = [
        (CREATED, 'Created'),
        (REPEATED, 'Breach persisted'),
        (ESCALATED, 'Escalated'),
        (REOPENED, 'Breach returned after recovery'),
        (CLEARED, 'Latest reading back within limits'),
        (ACKNOWLEDGED, 'Acknowledged'),
        (RESOLVED, 'Resolved'),
    ]

    alert = models.ForeignKey(Alert, on_delete=models.CASCADE, related_name='events')
    event_type = models.CharField(max_length=30, choices=EVENT_CHOICES)
    message = models.TextField(blank=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    observation = models.ForeignKey('patients.VitalReading', on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['created_at', 'id']

    def __str__(self):
        return f"{self.get_event_type_display()} - alert #{self.alert_id}"

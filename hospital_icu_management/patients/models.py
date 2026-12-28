from django.db import models
from datetime import date
from django.utils import timezone


class Patient(models.Model):
    GENDER_CHOICES = [('M', 'Male'), ('F', 'Female'), ('O', 'Other')]
    BLOOD_GROUP_CHOICES = [('A+', 'A+'), ('A-', 'A-'), ('B+', 'B+'), ('B-', 'B-'), ('O+', 'O+'), ('O-', 'O-'), ('AB+', 'AB+'), ('AB-', 'AB-')]

    patient_id = models.CharField(max_length=50, unique=True)
    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100)
    date_of_birth = models.DateField()
    gender = models.CharField(max_length=1, choices=GENDER_CHOICES)
    blood_group = models.CharField(max_length=5, choices=BLOOD_GROUP_CHOICES)
    phone = models.CharField(max_length=20)
    email = models.EmailField(blank=True, null=True)
    address = models.TextField()
    emergency_contact_phone = models.CharField(max_length=20)
    emergency_contact_name = models.CharField(max_length=100)
    emergency_contact_relationship = models.CharField(max_length=50, blank=True, null=True)
    allergies = models.TextField(blank=True, null=True)
    medical_history = models.TextField(blank=True, null=True)
    current_medications = models.TextField(blank=True, null=True)
    status = models.CharField(max_length=50, blank=True, null=True)
    room_number = models.CharField(max_length=20, blank=True, null=True)
    
    is_admitted = models.BooleanField(default=False)
    admission_date = models.DateTimeField(blank=True, null=True)
    discharge_date = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.first_name} {self.last_name} ({self.patient_id})"
    
    @property
    def age(self):
        if self.date_of_birth:
            today = date.today()
            return (
                today.year - self.date_of_birth.year
                - ((today.month, today.day) < (self.date_of_birth.month, self.date_of_birth.day))
            )
        return None

class VitalReading(models.Model):
    patient = models.ForeignKey('Patient', on_delete=models.CASCADE, related_name='vital_readings')
    timestamp = models.DateTimeField(default=timezone.now)
    blood_pressure_systolic = models.IntegerField(null=True, blank=True)
    blood_pressure_diastolic = models.IntegerField(null=True, blank=True)
    oxygen_saturation = models.IntegerField(null=True, blank=True)  # SpO2 percentage
    heart_rate = models.IntegerField(null=True, blank=True)  # BPM
    temperature = models.DecimalField(max_digits=4, decimal_places=1, null=True, blank=True)  # Celsius

    SOURCE_UNKNOWN = 'unknown'
    SOURCE_MANUAL = 'manual'
    SOURCE_SIMULATOR = 'simulator'
    SOURCE_DEMO = 'demo_seed'
    SOURCE_CHOICES = [
        (SOURCE_UNKNOWN, 'Unknown / legacy'),
        (SOURCE_MANUAL, 'Manual entry'),
        (SOURCE_SIMULATOR, 'Simulated monitor'),
        (SOURCE_DEMO, 'Synthetic demonstration data'),
    ]
    # Provenance, so synthetic/simulated readings are never mistaken for real ones.
    source = models.CharField(max_length=20, choices=SOURCE_CHOICES, default=SOURCE_UNKNOWN)
    recorded_by = models.ForeignKey('auth.User', on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='recorded_vitals')

    class Meta:
        ordering = ['-timestamp']
    
    def __str__(self):
        return f"{self.patient.first_name} {self.patient.last_name} - {self.timestamp.strftime('%Y-%m-%d %H:%M')}"
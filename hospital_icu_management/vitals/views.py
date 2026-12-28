from django.shortcuts import render
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.http import require_POST
from patients.models import Patient, VitalReading
from django.utils import timezone
from datetime import timedelta
import random

from accounts.permissions import any_role, can_record_observations
from monitoring import engine, services


def _monitor_patients():
    """Admitted patients; falls back to the first 10 patients when nobody is admitted (legacy behaviour)."""
    patients = Patient.objects.filter(is_admitted=True).order_by('-id')
    if not patients.exists():
        patients = Patient.objects.all().order_by('-id')[:10]
    return patients


@any_role
def realtime_vitals_dashboard(request):
    """Real-time vitals dashboard showing all patients with live graphs"""
    context = {
        'patients': _monitor_patients(),
        'can_simulate': can_record_observations(request.user),
    }
    return render(request, 'vitals/realtime_dashboard.html', context)


_STATUS_KEYS = {
    'bp_systolic': 'blood_pressure_systolic',
    'spo2': 'oxygen_saturation',
    'hr': 'heart_rate',
    'temp': 'temperature',
}


def _calculate_vital_status(vital_type, value):
    """Status of one vital using the SAME configured thresholds as the early-warning engine."""
    if value is None or vital_type not in _STATUS_KEYS:
        return 'normal'
    severity, _, _ = engine.classify_value(_STATUS_KEYS[vital_type], value, services.get_config())
    return severity if severity in ('warning', 'critical') else 'normal'


def _latest_dict(latest):
    data = {
        'blood_pressure_systolic': latest.blood_pressure_systolic if latest else None,
        'blood_pressure_diastolic': latest.blood_pressure_diastolic if latest else None,
        'oxygen_saturation': latest.oxygen_saturation if latest else None,
        'heart_rate': latest.heart_rate if latest else None,
        'temperature': float(latest.temperature) if latest and latest.temperature is not None else None,
        'timestamp': timezone.localtime(latest.timestamp).strftime('%Y-%m-%d %H:%M:%S') if latest else None,
    }
    if data['blood_pressure_systolic'] is not None:
        data['bp_status'] = _calculate_vital_status('bp_systolic', data['blood_pressure_systolic'])
    if data['oxygen_saturation'] is not None:
        data['spo2_status'] = _calculate_vital_status('spo2', data['oxygen_saturation'])
    if data['heart_rate'] is not None:
        data['hr_status'] = _calculate_vital_status('hr', data['heart_rate'])
    if data['temperature'] is not None:
        data['temp_status'] = _calculate_vital_status('temp', data['temperature'])
    return data


def _series(patient, since, limit):
    # Newest `limit` readings in the window, returned oldest -> newest for charting.
    readings = list(VitalReading.objects.filter(patient=patient, timestamp__gte=since)
                    .order_by('-timestamp', '-id')[:limit])[::-1]
    return readings, {
        'timestamps': [timezone.localtime(v.timestamp).strftime('%H:%M:%S') for v in readings],
        'blood_pressure_systolic': [v.blood_pressure_systolic for v in readings],
        'blood_pressure_diastolic': [v.blood_pressure_diastolic for v in readings],
        'oxygen_saturation': [v.oxygen_saturation for v in readings],
        'heart_rate': [v.heart_rate for v in readings],
        'temperature': [float(v.temperature) if v.temperature is not None else None for v in readings],
    }


def _patient_block(patient, since, limit):
    readings, series = _series(patient, since, limit)
    # Bug fix: the "latest" reading used to be the OLDEST reading of the hour.
    latest = VitalReading.objects.filter(patient=patient).order_by('-timestamp', '-id').first()
    return {
        'patient_id': patient.id,
        'patient_name': f"{patient.first_name} {patient.last_name}",
        'status': patient.status or 'monitoring',
        'room_number': patient.room_number or '',
        'patient_id_display': patient.patient_id or str(patient.id),
        **series,
        'latest': _latest_dict(latest),
    }


@any_role
def get_realtime_vitals(request, patient_id=None):
    """API endpoint to fetch real-time vitals data for a patient or all patients"""
    one_hour_ago = timezone.now() - timedelta(hours=1)
    if patient_id:
        try:
            patient = Patient.objects.get(id=patient_id)
        except Patient.DoesNotExist:
            return JsonResponse({'error': 'Patient not found'}, status=404)
        return JsonResponse(_patient_block(patient, one_hour_ago, 200))
    return JsonResponse({'patients': [_patient_block(p, one_hour_ago, 20) for p in _monitor_patients()]},
                        safe=False)


def _vital_payload(patient, vital):
    return {
        'patient_id': patient.id,
        'patient_name': f"{patient.first_name} {patient.last_name}",
        'vital': {
            'blood_pressure_systolic': vital.blood_pressure_systolic,
            'blood_pressure_diastolic': vital.blood_pressure_diastolic,
            'oxygen_saturation': vital.oxygen_saturation,
            'heart_rate': vital.heart_rate,
            'temperature': float(vital.temperature) if vital.temperature is not None else None,
            'timestamp': timezone.localtime(vital.timestamp).strftime('%Y-%m-%d %H:%M:%S'),
        }
    }


@require_POST
@any_role
def generate_vital_reading(request, patient_id=None):
    """SIMULATION: generate a synthetic reading (no physical sensor is connected).

    Readings are tagged source='simulator' and go through the same validation,
    persistence and early-warning evaluation as manual observations. POST-only
    (previously a GET request wrote to the database).
    """
    if not can_record_observations(request.user):
        return JsonResponse({'error': 'Not permitted to record observations.'}, status=403)
    if patient_id:
        try:
            patients = [Patient.objects.get(id=patient_id)]
        except Patient.DoesNotExist:
            return JsonResponse({'error': 'Patient not found'}, status=404)
    else:
        patients = list(_monitor_patients())

    generated = []
    for patient in patients:
        last_vital = VitalReading.objects.filter(patient=patient).order_by('-timestamp', '-id').first()
        new_vital = _generate_realistic_vital(patient, last_vital, request.user)
        generated.append(_vital_payload(patient, new_vital))
    if patient_id:
        return JsonResponse(generated[0])
    return JsonResponse({'readings': generated}, safe=False)


def _generate_realistic_vital(patient, last_vital=None, user=None):
    """Generate a simulated vital reading based on patient status and last reading"""
    if last_vital:
        base_systolic = last_vital.blood_pressure_systolic or 120
        base_diastolic = last_vital.blood_pressure_diastolic or 80
        base_spo2 = last_vital.oxygen_saturation or 98
        base_hr = last_vital.heart_rate or 72
        base_temp = float(last_vital.temperature) if last_vital.temperature else 37.0
    elif patient.status and patient.status.lower() == 'critical':
        base_systolic = random.randint(80, 100)
        base_diastolic = random.randint(50, 70)
        base_spo2 = random.randint(85, 92)
        base_hr = random.randint(100, 130)
        base_temp = random.uniform(38.0, 39.5)
    else:
        base_systolic = random.randint(110, 130)
        base_diastolic = random.randint(70, 85)
        base_spo2 = random.randint(95, 100)
        base_hr = random.randint(60, 90)
        base_temp = random.uniform(36.5, 37.5)

    # Small random walk (±5%, ±10% for patients flagged critical). Temperature uses a
    # small absolute step: the old ±5% of ~37 °C could jump almost 2 °C per reading.
    variation = 0.10 if patient.status and patient.status.lower() == 'critical' else 0.05
    new_systolic = max(60, min(180, int(base_systolic + random.uniform(-base_systolic * variation, base_systolic * variation))))
    new_diastolic = max(40, min(120, int(base_diastolic + random.uniform(-base_diastolic * variation, base_diastolic * variation))))
    new_diastolic = min(new_diastolic, new_systolic - 15)
    new_spo2 = max(70, min(100, int(base_spo2 + random.uniform(-base_spo2 * variation, base_spo2 * variation))))
    new_hr = max(40, min(180, int(base_hr + random.uniform(-base_hr * variation, base_hr * variation))))
    new_temp = max(35.0, min(41.0, base_temp + random.uniform(-0.3, 0.3)))

    result = services.record_observation(patient, {
        'blood_pressure_systolic': new_systolic,
        'blood_pressure_diastolic': new_diastolic,
        'oxygen_saturation': new_spo2,
        'heart_rate': new_hr,
        'temperature': round(new_temp, 1),
    }, user=user, source=VitalReading.SOURCE_SIMULATOR)
    return result['observation']

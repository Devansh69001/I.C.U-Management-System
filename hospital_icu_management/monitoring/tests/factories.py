"""Small test-data builders (fictional data only)."""
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.utils import timezone

from patients.models import Patient, VitalReading
from staff.models import Staff

TEST_PASSWORD = 'test-only-Pa55word!'  # used only inside the throw-away test database


def make_user(username, role=None, superuser=False):
    if superuser:
        user = User.objects.create_superuser(username, f'{username}@example.test', TEST_PASSWORD)
    else:
        user = User.objects.create_user(username, f'{username}@example.test', TEST_PASSWORD,
                                        first_name=username.title(), last_name='Tester')
    if role:
        Staff.objects.create(user=user, role=role, employee_id=f'EMP-{username}', shift='morning')
    return user


_counter = [0]


def make_patient(**kw):
    _counter[0] += 1
    defaults = dict(
        patient_id=f'TEST-{_counter[0]:04d}', first_name='Test', last_name=f'Patient{_counter[0]}',
        date_of_birth=date(1970, 1, 1), gender='O', blood_group='O+', phone='0000000000',
        address='Fictional address', emergency_contact_phone='0000000000',
        emergency_contact_name='Fictional Contact', status='stable', room_number=f'ICU-{_counter[0]}',
        is_admitted=True, admission_date=timezone.now() - timedelta(days=1),
    )
    defaults.update(kw)
    return Patient.objects.create(**defaults)


def add_reading(patient, minutes_ago=0, hr=80, spo2=97, sbp=120, dbp=78, temp=37.0, source='demo_seed'):
    return VitalReading.objects.create(
        patient=patient, timestamp=timezone.now() - timedelta(minutes=minutes_ago),
        heart_rate=hr, oxygen_saturation=spo2, blood_pressure_systolic=sbp,
        blood_pressure_diastolic=dbp, temperature=Decimal(str(temp)) if temp is not None else None,
        source=source,
    )

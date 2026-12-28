from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q
from .models import Patient
from .forms import PatientForm
from rest_framework import viewsets
from .models import Patient
from .serializers import PatientSerializer
import uuid
from django.utils import timezone
from django.db.models import ProtectedError
from accounts.permissions import any_role, role_required, ADMIN, DOCTOR, NURSE

@any_role
def patient_list(request):
    patients = Patient.objects.all().order_by('-admission_date')
    
    # Search functionality
    search_query = request.GET.get('search', '')
    if search_query:
        patients = patients.filter(
            Q(first_name__icontains=search_query) |
            Q(last_name__icontains=search_query) |
            Q(id__icontains=search_query)
        )
    
    # Status filter
    status_filter = request.GET.get('status', '')
    if status_filter:
        patients = patients.filter(status=status_filter)
    
    # Pagination
    paginator = Paginator(patients, 10)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)
    
    context = {
        'patients': page_obj,
        'is_paginated': page_obj.has_other_pages(),
        'page_obj': page_obj
    }
    return render(request, 'patients/patient_list.html', context)

@any_role
def patient_detail(request, pk):
    patient = get_object_or_404(Patient, pk=pk)
    context = {'patient': patient}
    return render(request, 'patients/patient_detail.html', context)

@role_required(ADMIN, NURSE)
def patient_create(request):
    if request.method == 'POST':
        form = PatientForm(request.POST)
        if form.is_valid():
            patient = form.save(commit=False)
            # if patient_id is blank/empty, generate one
            if not getattr(patient, 'patient_id', None):
                patient.patient_id = str(uuid.uuid4())
            if patient.is_admitted and not patient.admission_date:
                patient.admission_date = timezone.now()
            patient.save()
            messages.success(request, 'Patient added successfully!')
            return redirect('patient_detail', pk=patient.pk)
    else:
        form = PatientForm()

    # render template with form (include this if you weren't returning a response)
    return render(request, 'patients/patient_form.html', {'form': form})

@role_required(ADMIN, NURSE)
def patient_update(request, pk):
    patient = get_object_or_404(Patient, pk=pk)
    if request.method == 'POST':
        form = PatientForm(request.POST, instance=patient)
        if form.is_valid():
            patient = form.save(commit=False)
            if patient.is_admitted and not patient.admission_date:
                patient.admission_date = timezone.now()
            patient.save()
            messages.success(request, 'Patient updated successfully!')
            return redirect('patient_detail', pk=patient.pk)
    else:
        form = PatientForm(instance=patient)
    
    context = {'form': form, 'object': patient}
    return render(request, 'patients/patient_form.html', context)

@role_required(ADMIN)
def patient_delete(request, pk):
    patient = get_object_or_404(Patient, pk=pk)
    if request.method == 'POST':
        try:
            patient.delete()
        except ProtectedError:
            messages.error(request, 'This patient has medical documents on file, so the record cannot be deleted. '
                                    'Documents are protected from accidental deletion.')
            return redirect('patient_detail', pk=patient.pk)
        messages.success(request, 'Patient deleted successfully!')
        return redirect('patient_list')
    return render(request, 'patients/patient_confirm_delete.html', {'patient': patient})

class PatientViewSet(viewsets.ModelViewSet):
    queryset = Patient.objects.all()
    serializer_class = PatientSerializer

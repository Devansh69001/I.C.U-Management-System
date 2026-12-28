from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from .models import Prescription, TreatmentPlan
from .forms import PrescriptionForm, TreatmentPlanForm
from rest_framework import viewsets
from .models import Prescription
from .serializers import PrescriptionSerializer
from accounts.permissions import get_staff


def _is_author(request, obj):
    """Object-level check: doctors may only edit records they authored."""
    staff = get_staff(request.user)
    return request.user.is_superuser or (staff is not None and obj.doctor_id == staff.pk)
from accounts.permissions import any_role, role_required, ADMIN, DOCTOR, NURSE


@any_role
def prescription_list(request):
    prescriptions = Prescription.objects.select_related('patient', 'doctor').all().order_by('-created_at')
    context = {'prescriptions': prescriptions}
    return render(request, 'doctor/prescription_list.html', context)


@any_role
def prescription_detail(request, pk):
    prescription = get_object_or_404(Prescription, pk=pk)
    context = {'prescription': prescription}
    return render(request, 'doctor/prescription_detail.html', context)


@role_required(DOCTOR)
def prescription_update(request, pk):
    prescription = get_object_or_404(Prescription, pk=pk)
    if not _is_author(request, prescription):
        return render(request, '403.html', {'message': 'Only the prescribing doctor can edit this prescription.'}, status=403)
    if request.method == 'POST':
        form = PrescriptionForm(request.POST, instance=prescription)
        if form.is_valid():
            form.save()
            messages.success(request, 'Prescription updated successfully!')
            return redirect('prescription_detail', pk=prescription.pk)
    else:
        form = PrescriptionForm(instance=prescription)
    
    context = {'form': form, 'object': prescription}
    return render(request, 'doctor/prescription_form.html', context)


@any_role
def treatment_plan_list(request):
    plans = TreatmentPlan.objects.select_related('patient', 'doctor').all().order_by('-created_at')
    context = {'treatment_plans': plans}
    return render(request, 'doctor/treatment_plan_list.html', context)


@any_role
def treatment_plan_detail(request, pk):
    plan = get_object_or_404(TreatmentPlan, pk=pk)
    context = {'treatment_plan': plan}
    return render(request, 'doctor/treatment_plan_detail.html', context)


@role_required(DOCTOR)
def treatment_plan_update(request, pk):
    plan = get_object_or_404(TreatmentPlan, pk=pk)
    if not _is_author(request, plan):
        return render(request, '403.html', {'message': 'Only the authoring doctor can edit this treatment plan.'}, status=403)
    if request.method == 'POST':
        form = TreatmentPlanForm(request.POST, instance=plan)
        if form.is_valid():
            form.save()
            messages.success(request, 'Treatment plan updated successfully!')
            return redirect('treatment_plan_detail', pk=plan.pk)
    else:
        form = TreatmentPlanForm(instance=plan)
    
    context = {'form': form, 'object': plan}
    return render(request, 'doctor/treatment_plan_form.html', context)

@role_required(DOCTOR)
def prescription_create(request):
    if request.method == 'POST':
        form = PrescriptionForm(request.POST)
        doctor = get_staff(request.user)
        if doctor is None:
            messages.error(request, 'Your account has no staff profile, so it cannot author prescriptions.')
        elif form.is_valid():
            prescription = form.save(commit=False)
            prescription.doctor = doctor  # Links doctor
            prescription.save()
            messages.success(request, 'Prescription added successfully!')
            return redirect('prescription_list')
    else:
        form = PrescriptionForm()
    context = {'form': form}
    return render(request, 'doctor/prescription_form.html', context)

@role_required(DOCTOR)
def treatment_plan_create(request):
    if request.method == 'POST':
        form = TreatmentPlanForm(request.POST)
        doctor = get_staff(request.user)
        if doctor is None:
            messages.error(request, 'Your account has no staff profile, so it cannot author treatment plans.')
        elif form.is_valid():
            plan = form.save(commit=False)
            plan.doctor = doctor
            plan.save()
            messages.success(request, 'Treatment plan added successfully!')
            return redirect('treatment_plan_list')
    else:
        form = TreatmentPlanForm()
    context = {'form': form}
    return render(request, 'doctor/treatment_plan_form.html', context)


class PrescriptionViewSet(viewsets.ModelViewSet):
    queryset = Prescription.objects.all()
    serializer_class = PrescriptionSerializer
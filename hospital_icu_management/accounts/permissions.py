"""Role model and server-side permission checks shared by every app.

Roles come from staff.Staff.role ('admin', 'doctor', 'nurse'). A Django superuser without
a Staff profile is treated as an administrator. Any other account without a Staff profile
has NO access to clinical or management pages (it sees an "access pending" page) - this
prevents accounts created outside the staff workflow from silently getting full access.

`request.user.staff` raises RelatedObjectDoesNotExist for accounts without a Staff profile,
so always use get_staff()/get_role() instead of touching it directly.
"""
from functools import wraps

from django.core.exceptions import ObjectDoesNotExist
from django.http import JsonResponse
from django.shortcuts import redirect, render
from rest_framework.permissions import SAFE_METHODS, BasePermission

ADMIN, DOCTOR, NURSE = 'admin', 'doctor', 'nurse'
ALL_ROLES = (ADMIN, DOCTOR, NURSE)
CLINICAL_ROLES = (DOCTOR, NURSE)
ROLE_LABELS = {ADMIN: 'Administrator', DOCTOR: 'Doctor', NURSE: 'Nurse'}


def get_staff(user):
    """Return the user's Staff profile, or None if there is none."""
    if not getattr(user, 'is_authenticated', False):
        return None
    try:
        return user.staff
    except ObjectDoesNotExist:
        return None


def get_role(user):
    """Effective role: the Staff role, 'admin' for a superuser without a profile, else None."""
    if not getattr(user, 'is_authenticated', False) or not user.is_active:
        return None
    staff = get_staff(user)
    if staff and staff.role in ALL_ROLES:
        return staff.role
    if user.is_superuser:
        return ADMIN
    return None


def has_role(user, *roles):
    role = get_role(user)
    return role is not None and (not roles or role in roles)


def can_record_observations(user):
    """Nurses and doctors (and superusers) may enter vital-sign observations."""
    return has_role(user, *CLINICAL_ROLES) or (has_role(user) and user.is_superuser)


def can_manage_alerts(user):
    """Acknowledging/resolving clinical alerts is a clinical action: nurses, doctors, superusers."""
    return has_role(user, *CLINICAL_ROLES) or (has_role(user) and user.is_superuser)


def can_manage_patients(user):
    """Register / edit / admit / discharge patients."""
    return has_role(user, ADMIN, NURSE)


def can_discharge(user):
    return has_role(user, *ALL_ROLES)


def role_required(*roles):
    """View decorator: login + a valid role (any role if none given) + one of `roles`.

    Unauthenticated -> login redirect (JSON 401 for API-style requests).
    No valid role / wrong role -> HTTP 403 page (JSON 403 for API-style requests).
    """
    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            wants_json = (request.headers.get('x-requested-with') == 'XMLHttpRequest'
                          or 'application/json' in request.headers.get('accept', '')
                          or request.path.startswith(('/monitoring/api/', '/vitals/api/')))
            if not request.user.is_authenticated:
                if wants_json:
                    return JsonResponse({'error': 'Authentication required. Please log in again.'}, status=401)
                from django.contrib.auth.views import redirect_to_login
                return redirect_to_login(request.get_full_path())
            role = get_role(request.user)
            if role is None or (roles and role not in roles):
                msg = ('Your account has no staff role yet. Ask an administrator to approve it.' if role is None
                       else 'Your role (%s) is not permitted to perform this action.' % ROLE_LABELS[role])
                if wants_json:
                    return JsonResponse({'error': msg}, status=403)
                return render(request, '403.html', {'message': msg, 'role': role}, status=403)
            return view(request, *args, **kwargs)
        wrapper.required_roles = roles or ALL_ROLES
        return wrapper
    return decorator


any_role = role_required()


class RoleApiPermission(BasePermission):
    """REST API: reads need a valid staff role; writes are administrator-only."""
    message = 'A valid staff role is required; changes through the API are restricted to administrators.'

    def has_permission(self, request, view):
        role = get_role(request.user)
        if role is None:
            return False
        if request.method in SAFE_METHODS:
            return True
        return role == ADMIN

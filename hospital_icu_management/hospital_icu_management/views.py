from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render

from accounts.permissions import ROLE_LABELS, get_role, get_staff

# Registration lives in accounts.views.register_view; the home page is the role dashboard in
# monitoring.dashboards.home.


def logout_view(request):
    logout(request)
    messages.success(request, 'You have been logged out.')
    return redirect('login')


@login_required
def profile_view(request):
    role = get_role(request.user)
    return render(request, 'registration/profile.html', {
        'staff': get_staff(request.user), 'role_label': ROLE_LABELS.get(role, 'No staff role assigned'),
    })


@login_required
def settings_view(request):
    role = get_role(request.user)
    return render(request, 'registration/settings.html', {
        'staff': get_staff(request.user), 'role_label': ROLE_LABELS.get(role, 'No staff role assigned'),
    })

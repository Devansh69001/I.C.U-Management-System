from django.contrib import messages
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.views import LoginView
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.shortcuts import redirect, render

from staff.models import Staff

from .forms import CustomLoginForm

# Self-registration may only request a clinical role. Administrator accounts are created by an
# existing administrator (Staff -> Add) or with `createsuperuser` - never self-assigned.
SELF_REGISTER_ROLES = {'doctor': 'Doctor', 'nurse': 'Nurse'}


def register_view(request):
    """Self-registration. The account is created INACTIVE and must be approved by an administrator."""
    if request.user.is_authenticated:
        return redirect('home')
    if request.method != 'POST':
        return render(request, 'registration/register.html', {'roles': SELF_REGISTER_ROLES})

    data = {k: request.POST.get(k, '').strip() for k in
            ('first_name', 'last_name', 'username', 'email', 'role', 'phone', 'employee_id')}
    password1, password2 = request.POST.get('password1', ''), request.POST.get('password2', '')
    ctx = {'roles': SELF_REGISTER_ROLES, 'data': data}

    errors = []
    if not data['username']:
        errors.append('Username is required.')
    elif User.objects.filter(username__iexact=data['username']).exists():
        errors.append('That username is already taken.')
    if data['role'] not in SELF_REGISTER_ROLES:
        errors.append('Choose Doctor or Nurse. Administrator accounts are created by an administrator.')
    if not data['employee_id']:
        errors.append('Employee ID is required.')
    elif Staff.objects.filter(employee_id=data['employee_id']).exists():
        errors.append('That Employee ID is already registered.')
    if password1 != password2:
        errors.append('Passwords do not match.')
    else:
        try:
            validate_password(password1, User(username=data['username'], email=data['email'],
                                              first_name=data['first_name'], last_name=data['last_name']))
        except ValidationError as exc:
            errors.extend(exc.messages)
    if errors:
        for e in errors:
            messages.error(request, e)
        return render(request, 'registration/register.html', ctx, status=400)

    try:
        with transaction.atomic():
            user = User.objects.create_user(
                username=data['username'], email=data['email'], password=password1,
                first_name=data['first_name'], last_name=data['last_name'], is_active=False)
            Staff.objects.create(user=user, role=data['role'], employee_id=data['employee_id'],
                                 phone=data['phone'], department='ICU', shift='morning')
    except IntegrityError:
        messages.error(request, 'Registration failed because of a duplicate entry. Please check your details.')
        return render(request, 'registration/register.html', ctx, status=400)
    messages.success(request, 'Account requested. An administrator must approve it before you can sign in.')
    return redirect('login')


class CustomLoginView(LoginView):
    authentication_form = CustomLoginForm
    template_name = 'registration/login.html'
    redirect_authenticated_user = True

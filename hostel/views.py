# Django standard imports
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib import messages
from django.contrib.auth.models import User
from django.http import JsonResponse, HttpResponseRedirect
from django.db.models import Q, Sum, Count
from django.utils import timezone
from datetime import datetime, timedelta, date
from decimal import Decimal
from django.urls import reverse
from .roles import staff_member_required  # role-aware: Owner, University Admin, Warden

# Stripe payment imports
import stripe

from django.conf import settings
from django.http import HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.core.paginator import PageNotAnInteger
from django.core.mail import send_mail
# Removed FeeReminder import if it's not needed

# ReportLab imports for document generation and styling
from reportlab.lib.pagesizes import letter
from reportlab.platypus import SimpleDocTemplate, Spacer, Paragraph, Table
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import TableStyle
from reportlab.lib import colors

# Django imports for pagination
from django.core.paginator import EmptyPage, Paginator

# CSV functionality import
import csv

# Application-specific imports
from .models import Room, Hostel, RoomType, Student, MessPaymentRequest, ShowcaseNotice, StudentShowcaseNotice, StripePayment, Payment, NoticeBoard
from .forms import ShowcaseNoticeForm  # Assuming you have a form for ShowcaseNotice

# Error handling imports
from django.core.exceptions import ValidationError  # Import ValidationError

# Models
from .models import MessMenu, MessAttendance, MessBill, MessPayment, MessPaymentRequest, MessMembership, ShowcaseNotice, Student, Admin, VisitorRequest, Profile, Visitor, Room, Hostel, Fingerprint, MessRequest

# Forms
from .forms import ShowcaseNoticeForm, MessMembershipForm

# Image processing
from PIL import Image
from io import BytesIO
from django.core.files.uploadedfile import InMemoryUploadedFile

from .forms import *
from .forms import  MessMembershipForm
from django.db import IntegrityError, transaction
from .models import Complaint, Payment
from .models import FeeReminder  # or wherever FeeReminder is defined
from .models import AuditLog, NotificationLog
from . import roles
from .roles import (
    get_user_role, set_user_role, is_staff_role, is_management, is_warden,
    scope_queryset, can_access_student, can_access_hostel, forbidden, role_label,
    warden_hostel_ids, warn_no_hostels,
)
from .utils import email as notify
from .utils import portal_notifications as portal
from .utils import verification
from .utils.audit import log_action

# Define PAYMENT_STATUS_CHOICES if not already defined
PAYMENT_STATUS_CHOICES = [
    ('NOT_PAID', 'Not Paid'),
    ('PARTIALLY_PAID', 'Partially Paid'),
    ('FULLY_PAID', 'Fully Paid'),
]

# ===========================
# Custom User Creation Form
# ===========================

class CustomUserCreationForm(forms.Form):
    name = forms.CharField(max_length=255, widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Full Name'}))
    email = forms.EmailField(widget=forms.EmailInput(attrs={'class': 'form-control', 'placeholder': 'Email Address'}))
    username = forms.CharField(max_length=150, widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Username'}))
    password = forms.CharField(widget=forms.PasswordInput(attrs={'class': 'form-control', 'placeholder': 'Password'}))
    confirm_password = forms.CharField(widget=forms.PasswordInput(attrs={'class': 'form-control', 'placeholder': 'Confirm Password'}))

    # Student fields
    registration_number = forms.CharField(max_length=20, required=False, widget=forms.TextInput(attrs={'class': 'form-control student-field', 'placeholder': 'Registration Number'}))
    department = forms.CharField(max_length=100, required=False, widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Department'}))
    contact_info = forms.CharField(max_length=15, required=False, widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Contact Number'}))
    father_name = forms.CharField(max_length=100, required=False, widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Father\'s Name'}))
    address = forms.CharField(required=False, widget=forms.Textarea(attrs={'class': 'form-control', 'placeholder': 'Address', 'rows': 3}))
    profile_picture = forms.ImageField(required=False, widget=forms.ClearableFileInput(attrs={'class': 'form-control'}))

    def clean_registration_number(self):
        registration_number = self.cleaned_data.get('registration_number')
        registration_type = self.data.get('registration_type')
        
        # Only validate registration number if registering as a student
        if registration_type == 'user' and registration_number:
            if Student.objects.filter(Registration_Number=registration_number).exists():
                raise forms.ValidationError("This Registration Number already exists!")
        return registration_number

# ===========================
# User Login Function
# User Registration Function
# User Logout Function
# ===========================

def _user_is_admin(user):
    """Kept for older code paths: any management role (Platform Owner or University Admin)."""
    return is_management(user)


LOGIN_TABS = [
    ('student', 'Student'),
    ('warden', 'Warden'),
    ('university_admin', 'University Admin'),
    ('platform_owner', 'Platform Owner'),
]
REGISTER_TABS = [
    ('student', 'Student'),
    ('warden', 'Warden'),
    ('university_admin', 'University Admin'),
]


def _dashboard_for(user):
    return roles.ROLE_DASHBOARD_URL.get(get_user_role(user), 'login')


UNVERIFIED_LOGIN_MESSAGE = ("Please verify your email before signing in. "
                            "Check your inbox or resend the verification link.")
VERIFY_SESSION_KEY = 'verify_user_id'


def _unverified_login(request, user, context):
    """Password was right but the email isn't verified: block, and offer a resend."""
    request.session[VERIFY_SESSION_KEY] = user.pk
    log_action(request, 'login_unverified', target_user=user, actor=user, details='email not verified')
    context.update({
        'unverified': True,
        'unverified_email': verification.mask_email(user.email),
    })
    return render(request, 'user_auth/login.html', context)


def user_login(request):
    from django.utils.http import url_has_allowed_host_and_scheme

    selected_tab = request.POST.get('login_type') or request.GET.get('role') or 'student'
    if selected_tab not in roles.TAB_TO_ROLE:
        selected_tab = 'student'
    selected_tab = roles.ROLE_TO_TAB[roles.TAB_TO_ROLE[selected_tab]]  # 'user' -> 'student', 'admin' -> 'university_admin'
    context = {'login_tabs': LOGIN_TABS, 'selected_tab': selected_tab}

    if request.method == 'GET' and request.user.is_authenticated and get_user_role(request.user):
        return redirect(_dashboard_for(request.user))

    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '')
        selected_role = roles.TAB_TO_ROLE[selected_tab]

        user = authenticate(request, username=username, password=password)

        if user is None:
            inactive = User.objects.filter(username=username, is_active=False).first()
            if inactive is not None and inactive.check_password(password):
                if verification.needs_verification(inactive):
                    return _unverified_login(request, inactive, context)
                messages.error(request, "This account is not active yet. It may be waiting for approval by the Platform Owner.")
            else:
                messages.error(request, "Invalid username or password.")
            return render(request, 'user_auth/login.html', context)

        if verification.needs_verification(user):
            return _unverified_login(request, user, context)

        actual_role = get_user_role(user)
        if actual_role is None:
            messages.error(request, "No role is assigned to this account yet. Please contact the administration office.")
            log_action(request, 'login_failed', target_user=user, actor=user, details='no role assigned')
            return render(request, 'user_auth/login.html', context)

        if actual_role != selected_role:
            label = role_label(actual_role)
            messages.error(request, f"This account is registered as {label}. Please select the {label} tab.")
            context['suggested_tab'] = roles.ROLE_TO_TAB[actual_role]
            log_action(request, 'login_wrong_role', target_user=user, actor=user,
                       details=f"selected {role_label(selected_role)}, account is {label}")
            return render(request, 'user_auth/login.html', context)

        if actual_role == roles.STUDENT and not Student.objects.filter(user=user).exists():
            messages.error(request, "No student profile is linked to this account. Please contact the hostel office.")
            return render(request, 'user_auth/login.html', context)

        login(request, user)
        log_action(request, 'login', target_user=user, details=f"as {role_label(actual_role)}")
        next_url = request.POST.get('next') or request.GET.get('next')
        if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()},
                                                         require_https=request.is_secure()):
            return redirect(next_url)
        return redirect(_dashboard_for(user))

    return render(request, 'user_auth/login.html', context)


def user_register(request):
    selected_tab = request.POST.get('registration_type') or request.GET.get('role') or 'student'
    if selected_tab not in roles.TAB_TO_ROLE:
        selected_tab = 'student'
    role = roles.TAB_TO_ROLE[selected_tab]
    context = {'register_tabs': REGISTER_TABS,
               'staff_signup_requires_approval': getattr(settings, 'STAFF_SIGNUP_REQUIRES_APPROVAL', False),
               'email_verification_required': verification.verification_required()}

    blocked = False
    if role not in roles.SELF_REGISTER_ROLES:
        # Platform Owner accounts are created with `python manage.py set_role`, never from this page.
        if request.method == 'POST':
            messages.error(request, "Platform Owner accounts can't be created from the registration page.")
            log_action(request, 'register_blocked', details='attempted Platform Owner self-registration')
            blocked = True
        role = roles.STUDENT
    selected_tab = roles.ROLE_TO_TAB[role]
    context['selected_tab'] = selected_tab

    if request.method == 'POST' and not blocked:
        form = CustomUserCreationForm(request.POST, request.FILES)
        context['form'] = form

        # Student fields are only required for students.
        is_student = role == roles.STUDENT
        form.fields['registration_number'].required = is_student

        if form.is_valid():
            name = form.cleaned_data['name']
            email = form.cleaned_data['email']
            username = form.cleaned_data['username']
            password = form.cleaned_data['password']
            confirm_password = form.cleaned_data['confirm_password']

            if password != confirm_password:
                messages.error(request, "Passwords do not match.")
                return render(request, 'user_auth/register.html', context)

            if User.objects.filter(username=username).exists():
                messages.error(request, "Username already exists. Please choose a different one.")
                return render(request, 'user_auth/register.html', context)

            needs_approval = (role in (roles.WARDEN, roles.UNIVERSITY_ADMIN)
                              and getattr(settings, 'STAFF_SIGNUP_REQUIRES_APPROVAL', False))
            try:
                with transaction.atomic():
                    user = User.objects.create_user(username=username, email=email, password=password)
                    parts = name.split()
                    user.first_name = parts[0] if parts else ''
                    user.last_name = ' '.join(parts[1:])
                    user.is_active = not needs_approval
                    user.save()

                    set_user_role(user, role)
                    profile = Profile.objects.get(user=user)
                    if form.cleaned_data.get('contact_info'):
                        profile.contact_info = form.cleaned_data['contact_info']
                        profile.save(update_fields=['contact_info'])

                    if role == roles.UNIVERSITY_ADMIN:
                        Admin.objects.create(
                            Name=name,
                            Email=email,
                            Password=user.password,  # store the hash, never the plain password
                            Contact_Information=form.cleaned_data.get('contact_info') or email,
                            Admin_Role='University Admin',
                        )
                    elif role == roles.STUDENT:
                        Student.objects.create(
                            user=user,
                            F_Name=user.first_name,
                            L_Name=user.last_name,
                            Registration_Number=form.cleaned_data['registration_number'],
                            Department=form.cleaned_data['department'] or '',
                            Contact_Info=form.cleaned_data['contact_info'] or '',
                            FatherName=form.cleaned_data['father_name'] or '',
                            Address=form.cleaned_data['address'] or '',
                            fee_status="NOT_PAID",
                            profile_picture=form.cleaned_data['profile_picture'],
                        )
            except IntegrityError:
                messages.error(request, "That username or registration number is already taken.")
                return render(request, 'user_auth/register.html', context)
            except Exception as e:
                messages.error(request, f"Registration failed: {str(e)}")
                return render(request, 'user_auth/register.html', context)

            log_action(request, 'register', target_user=user, actor=user,
                       details=f"self-registered as {role_label(role)}" + (" (pending approval)" if needs_approval else ""))

            if verification.verification_required():
                verification.mark_unverified(user)
                sent_ok, link = verification.send_verification_email(request, user)
                notify.notify_registration(user, role, pending_approval=needs_approval, verification_pending=True)
                request.session[VERIFY_SESSION_KEY] = user.pk
                request.session['verification_dev'] = _verification_dev_info(sent_ok, link)
                return redirect('verification_sent')

            notify.notify_registration(user, role, pending_approval=needs_approval)
            if needs_approval:
                messages.success(request, f"{role_label(role)} registration received. You can sign in once the Platform Owner approves your account.")
            else:
                messages.success(request, f"{role_label(role)} registration successful. Select the {role_label(role)} tab to sign in.")
            return redirect(f"{reverse('login')}?role={selected_tab}")
        else:
            for field, errors in form.errors.items():
                for error in errors:
                    messages.error(request, f"{field}: {error}")
    else:
        context['form'] = CustomUserCreationForm()

    return render(request, 'user_auth/register.html', context)

def user_logout(request):
    if request.user.is_authenticated:
        log_action(request, 'logout')
    logout(request)
    return redirect('login')


# ===========================
# Email verification (self-registered accounts)
# ===========================

def _verification_dev_info(sent_ok, link):
    """Local-testing helper, like the password reset page: with DEBUG=True the
    'check your inbox' page also shows the link (only ever the requester's own)."""
    if not settings.DEBUG:
        return None
    return {'console': 'console' in getattr(settings, 'EMAIL_BACKEND', ''), 'send_failed': not sent_ok, 'link': link}


def _pending_verification_user(request):
    user_id = request.session.get(VERIFY_SESSION_KEY)
    if not user_id:
        return None
    user = User.objects.filter(pk=user_id).first()
    if user is None or not verification.needs_verification(user):
        request.session.pop(VERIFY_SESSION_KEY, None)
        return None
    return user


def verification_sent(request):
    """'Check your Gmail inbox' page shown after registration and after a resend."""
    user = _pending_verification_user(request)
    return render(request, 'user_auth/verification_sent.html', {
        'pending_user': user,
        'masked_email': verification.mask_email(user.email) if user else '',
        'cooldown': verification.cooldown_remaining(user) if user else 0,
        'dev_info': request.session.pop('verification_dev', None),
        'valid_hours': max(1, int(getattr(settings, 'EMAIL_VERIFICATION_TIMEOUT', 86400)) // 3600),
    })


def resend_verification(request):
    """Send a fresh verification link.

    POST with no email resends to the account remembered in the session (after
    registration or a blocked sign-in). POST with an email resends to every
    unverified account using it. The answer is the same whether or not the email
    exists, and each account can only be sent one email per cooldown period.
    """
    if request.method != 'POST':
        return render(request, 'user_auth/resend_verification.html')

    email = request.POST.get('email', '').strip()
    if email:
        candidates = [u for u in User.objects.filter(email__iexact=email) if verification.needs_verification(u)]
    else:
        pending = _pending_verification_user(request)
        candidates = [pending] if pending else []
        if not candidates:
            messages.info(request, "Your email is already verified, or the session expired. "
                                   "Enter your email below to get a new link.")
            return redirect('resend_verification')

    for user in candidates:
        wait = verification.cooldown_remaining(user)
        if wait:
            request.session[VERIFY_SESSION_KEY] = user.pk
            messages.warning(request, f"A verification email was sent a moment ago. "
                                      f"Please wait {wait} seconds before asking for another one.")
            return redirect('verification_sent')

    dev_info = None
    for user in candidates:
        sent_ok, link = verification.send_verification_email(request, user)
        log_action(request, 'verification_resent', target_user=user, actor=user)
        request.session[VERIFY_SESSION_KEY] = user.pk
        dev_info = _verification_dev_info(sent_ok, link)

    request.session['verification_dev'] = dev_info
    messages.success(request, "If an unverified account uses that address, a new verification link is on its way."
                     if email else "A new verification link is on its way.")
    return redirect('verification_sent')


def verify_email(request, uidb64, token):
    """Open the link from the verification email."""
    user = verification.user_from_uidb64(uidb64)
    role = get_user_role(user) if user else None
    tab = roles.ROLE_TO_TAB.get(role, 'student')

    if user is not None and verification.token_generator.check_token(user, token):
        verification.confirm(user)
        request.session.pop(VERIFY_SESSION_KEY, None)
        log_action(request, 'email_verified', target_user=user, actor=user)
        pending_approval = not user.is_active
        if role:
            notify.notify_welcome(user, role, pending_approval=pending_approval)
        if pending_approval:
            messages.success(request, "Your email is verified. You can sign in once the Platform Owner approves your account.")
        else:
            messages.success(request, "Your email is verified. You can sign in now.")
        return redirect(f"{reverse('login')}?role={tab}")

    if user is not None and not verification.needs_verification(user):
        messages.info(request, "This email address is already verified. Please sign in.")
        return redirect(f"{reverse('login')}?role={tab}")

    if user is not None:
        request.session[VERIFY_SESSION_KEY] = user.pk  # lets the page's resend button work
    return render(request, 'user_auth/verify_email_invalid.html', {'can_resend_here': user is not None}, status=400)


# ===========================
# Forgot Password / Password Reset Functions
# ===========================
from django.contrib.auth.tokens import default_token_generator
from django.contrib.auth.forms import SetPasswordForm
from django.utils.http import urlsafe_base64_encode, urlsafe_base64_decode
from django.utils.encoding import force_bytes, force_str
import logging

password_reset_logger = logging.getLogger(__name__)


def _email_is_console_backend():
    return 'console' in getattr(settings, 'EMAIL_BACKEND', '')


def password_reset_request(request):
    """Step 1: user enters their registered email; a reset link is emailed to them."""
    if request.method == 'POST':
        email = request.POST.get('email', '').strip()

        if not email:
            messages.error(request, "Please enter your registered email address.")
            return render(request, 'user_auth/password_reset_form.html')

        users = User.objects.filter(email__iexact=email, is_active=True)
        dev_links = []
        send_failed = False

        for user in users:
            uid = urlsafe_base64_encode(force_bytes(user.pk))
            token = default_token_generator.make_token(user)
            reset_link = request.build_absolute_uri(
                reverse('password_reset_confirm', kwargs={'uidb64': uid, 'token': token})
            )
            valid_minutes = int(getattr(settings, 'PASSWORD_RESET_TIMEOUT', 3600) // 60)
            subject = "Reset your UniAdmin password"
            body = (
                f"Hello {user.get_full_name() or user.username},\n\n"
                f"We received a request to reset the password for your UniAdmin account "
                f"(username: {user.username}).\n\n"
                f"Open this link to choose a new password:\n{reset_link}\n\n"
                f"This link can be used once and expires in {valid_minutes} minutes.\n"
                f"If you did not request this, you can ignore this email."
            )
            try:
                notify.send_notification('password_reset', subject, body, [user.email],
                                         related_user=user, fail_silently=False)
            except Exception as e:
                send_failed = True
                password_reset_logger.exception("Password reset email failed for user %s", user.pk)
                print(f"[password-reset] Email sending failed ({e}). Reset link for {user.username}: {reset_link}")
            if settings.DEBUG:
                dev_links.append(reset_link)

        if send_failed and not settings.DEBUG:
            messages.error(request, "We couldn't send the reset email right now. Please try again later or contact the administrator.")
            return render(request, 'user_auth/password_reset_form.html', {'email': email})

        # Dev fallback: show the link on the next page when running locally (DEBUG=True).
        request.session['password_reset_dev'] = {
            'console': _email_is_console_backend(),
            'links': dev_links,
            'send_failed': send_failed,
        } if settings.DEBUG else None

        # Same response whether or not the email exists, so accounts can't be discovered.
        return redirect('password_reset_done')

    return render(request, 'user_auth/password_reset_form.html')


def password_reset_done(request):
    """Step 2: tell the user to check their inbox."""
    dev_info = request.session.pop('password_reset_dev', None)
    return render(request, 'user_auth/password_reset_done.html', {'dev_info': dev_info})


def password_reset_confirm(request, uidb64, token):
    """Step 3: validate the token from the email link and let the user set a new password."""
    try:
        uid = force_str(urlsafe_base64_decode(uidb64))
        user = User.objects.get(pk=uid)
    except (TypeError, ValueError, OverflowError, User.DoesNotExist):
        user = None

    if user is None or not default_token_generator.check_token(user, token):
        return render(request, 'user_auth/password_reset_confirm.html', {'validlink': False})

    if request.method == 'POST':
        form = SetPasswordForm(user, request.POST)
        if form.is_valid():
            form.save()  # hashes the password; this also invalidates the reset token
            messages.success(request, "Your password has been reset. You can now sign in with your new password.")
            return redirect('password_reset_complete')
        for field, errors in form.errors.items():
            for error in errors:
                messages.error(request, error)
    else:
        form = SetPasswordForm(user)

    return render(request, 'user_auth/password_reset_confirm.html', {
        'validlink': True,
        'form': form,
        'reset_user': user,
    })


def password_reset_complete(request):
    """Step 4: success page that sends the user back to login."""
    return render(request, 'user_auth/password_reset_complete.html')


# ===========================
# Dashboard View for Admin
# Student Dashboard View Function
# ===========================
@login_required
def dashboard(request):
    # Get unread counts  
    unread_complaints = Complaint.objects.filter(is_read=False).count()
    
    # Change this line to count PENDING requests that are also unread
    pending_visitor_requests = VisitorRequest.objects.filter(status='PENDING', is_read=False).count()
    
    # Add unread mess requests
    unread_mess_requests = MessRequest.objects.filter(is_read=False).count()  # Assuming `is_read` tracks whether a request is read
    
    # Rest of your dashboard function remains the same
    total_students = Student.objects.count()
    students_with_paid_payment = Payment.objects.filter(Fee_Status='PAID').values('Student_ID').distinct().count()
    
    # Room statistics: Ensure rooms are assigned
    rooms = Room.objects.all()  # This should always assign rooms
    available_rooms = 0
    if rooms:
        available_rooms = sum(1 for room in rooms if room.is_available)  # Now you can use `is_available` directly
    
    # Complaint statistics
    total_complaints = Complaint.objects.count()
    recent_complaints = Complaint.objects.order_by('-Created_At')[:5]
    
    # Active notices query
    current_date = timezone.now()
    active_notices_query = NoticeBoard.objects.filter(
        Is_Active=True
    ).filter(
        Q(Expiry_Date__isnull=True) | Q(Expiry_Date__gte=current_date)
    )
    
    # Get the count of active notices
    active_notices_count = active_notices_query.count()
    
    # Get the actual notices for display (limited to 5)
    active_notices = active_notices_query.order_by('-Created_At')[:5]
    
    # Get today's mess menu
    today_weekday = current_date.strftime('%a').upper()[:3]  # Get the current day of the week in shortened uppercase form
    today_menu = {}
    
    # Fetch today's menu items for all meal times
    meal_times = ['BF', 'LN', 'ET', 'DN']
    for meal_time in meal_times:
        try:
            menu_item = MessMenu.objects.filter(day=today_weekday, meal_time=meal_time).first()
            today_menu[meal_time] = menu_item
        except:
            today_menu[meal_time] = None
    
    # Get the meal names for display
    meal_names = dict(MessMenu.MEAL_CHOICES)
    
    context = {
        'total_students': total_students,
        'students_with_paid_payment': students_with_paid_payment,
        'available_rooms': available_rooms,
        'total_complaints': total_complaints,
        'unread_complaints': unread_complaints,
        'complaints': recent_complaints,
        'notices': active_notices,
        'active_notices': active_notices_count,
        'pending_visitor_requests': pending_visitor_requests,
        'unread_mess_requests': unread_mess_requests,
        'today_menu': today_menu,
        'meal_names': meal_names,
    }
    
    return render(request, 'dashboard.html', context)

@login_required
def student_dashboard(request):
    # Ensure the logged-in user is a student
    if not hasattr(request.user, 'student'):
        messages.error(request, "Access denied. Student account required.")
        return redirect('login')
    
    student = request.user.student
    
    # Get recent notices for the student
    recent_notices = live_notices().order_by('-Created_At')[:5]
    
    # Fetch the student's associated Showcase Notices
    student_showcase_notices = StudentShowcaseNotice.objects.filter(student=student).order_by('-notice__created_date')
    
    # Count the unread showcase notices for the student
    unread_showcase_notices_count = StudentShowcaseNotice.objects.filter(student=student, read=False).count()
    
    # Get room and hostel details
    room = student.Room_ID
    hostel = student.Hostel_ID
    
    # Calculate fee status - With correct attribute names
    total_fee = getattr(student, 'total_fee', None) or \
                getattr(student, 'Total_Fee', None) or \
                getattr(student, 'fee_amount', None) or \
                0
    paid_amount = getattr(student, 'total_paid_amount', None) or \
                  getattr(student, 'paid_amount', None) or \
                  getattr(student, 'Paid_Amount', None) or \
                  0
                
    # Use the calculate_remaining_fee method if it exists, otherwise calculate manually
    if hasattr(student, 'calculate_remaining_fee') and callable(getattr(student, 'calculate_remaining_fee')):
        remaining_fee = student.calculate_remaining_fee()
    else:
        remaining_fee = float(total_fee) - float(paid_amount)
    
    # Calculate the percentage of fee paid
    fee_percentage = (float(paid_amount) / float(total_fee) * 100) if float(total_fee) > 0 else 0
    
    # Mess fee data
    # Get all attendance records for the student for the current month
    today = timezone.now().date()
    first_day = today.replace(day=1)
    
    # FIXED: Calculate last day of month properly
    if today.month == 12:
        # For December, next month is January of next year
        last_day = today.replace(year=today.year + 1, month=1, day=1) - timezone.timedelta(days=1)
    else:
        # For other months, go to next month
        last_day = today.replace(month=today.month + 1, day=1) - timezone.timedelta(days=1)
    
    attendance_records = MessAttendance.objects.filter(
        student=student,
        date__range=[first_day, last_day],
        is_present=True
    )
    
    # Calculate total mess cost for the month
    total_mess_cost = sum(record.price_charged for record in attendance_records)
    
    # Get approved payment records for the month
    approved_payments = MessPaymentRequest.objects.filter(
        student=student,
        request_date__date__range=[first_day, last_day],
        status='APPROVED'
    )
    
    # Calculate total paid for the month
    total_paid = sum(payment.amount for payment in approved_payments)
    
    # Calculate remaining mess dues for the month
    current_mess_dues = total_mess_cost - total_paid if total_paid < total_mess_cost else 0
    
    # Get today's mess menu
    current_date = timezone.now()
    today_weekday = current_date.strftime('%a').upper()[:3]  # Get the current day of the week in shortened uppercase form
    today_menu = {}
    
    # Fetch today's menu items for all meal times
    meal_times = ['BF', 'LN', 'ET', 'DN']
    for meal_time in meal_times:
        try:
            menu_item = MessMenu.objects.filter(day=today_weekday, meal_time=meal_time).first()
            today_menu[meal_time] = menu_item
        except:
            today_menu[meal_time] = None
    
    # Prepare context data for the dashboard
    context = {
        'student': student,
        'recent_notices': recent_notices,
        'student_showcase_notices': student_showcase_notices,
        'unread_showcase_notices_count': unread_showcase_notices_count,
        'room': room,
        'hostel': hostel,
        'room_mates': list(room.students.exclude(pk=student.pk).order_by('F_Name')) if room else [],
        'fee_status': {
            'total': total_fee,
            'paid': paid_amount,
            'remaining': remaining_fee,
            'percentage': round(fee_percentage, 2)
        },
        'mess_fee_status': {
            'total_cost': total_mess_cost,
            'total_paid': total_paid,
            'remaining_due': current_mess_dues,
            'percentage_paid': (total_paid / total_mess_cost * 100) if total_mess_cost > 0 else 0
        },
        'today_menu': today_menu
    }
    
    # Render the student dashboard page
    return render(request, 'student_dashboard.html', context)
# ===========================
# Student Profile View Function
# ===========================

@login_required
def std_profile(request):
    """Student's own profile: view and edit personal details and the profile photo.

    GET  shows the profile in the light-blue UniAdmin layout.
    POST (multipart, CSRF-protected) validates with StudentProfileForm, saves the User
         (first/last name, email) and Student records together, and redirects back with a
         green toast. Hostel, room, registration number and fees stay read-only here.
    """
    from .forms import StudentProfileForm, PROFILE_PHOTO_MAX_MB
    from .validation import email_domain_suggestion

    student = get_object_or_404(Student.objects.select_related('user', 'Hostel_ID', 'Room_ID'), user=request.user)
    user = student.user

    if request.method == 'POST':
        form = StudentProfileForm(request.POST, request.FILES, student=student)
        if form.is_valid():
            data = form.cleaned_data
            old_photo = student.profile_picture.name if student.profile_picture else ''
            student.F_Name = data['first_name']
            student.L_Name = data['last_name']
            student.FatherName = data['father_name']
            student.Contact_Info = data['contact_info']
            student.Department = data['department']
            student.Address = data['address']
            new_photo = data.get('profile_picture')
            if new_photo and hasattr(new_photo, 'content_type'):
                student.profile_picture = new_photo
            elif data.get('remove_picture'):
                student.profile_picture = None
            email_changed = (user.email or '').lower() != data['email']
            with transaction.atomic():
                user.first_name = data['first_name']
                user.last_name = data['last_name']
                if email_changed:
                    # Accounts that sign in with their email address keep doing so.
                    if '@' in (user.username or '') and \
                            not User.objects.filter(username__iexact=data['email']).exclude(pk=user.pk).exists():
                        user.username = data['email']
                    user.email = data['email']
                user.save()
                student.save()
            current_photo = student.profile_picture.name if student.profile_picture else ''
            if old_photo and old_photo != current_photo:
                try:
                    student.profile_picture.storage.delete(old_photo)
                except Exception:  # a missing old file must never break the save
                    pass
            log_action(request, 'profile_updated', target_user=user,
                       details='Student updated own profile' + (' (email changed)' if email_changed else ''))
            hint = email_domain_suggestion(data['email'])
            if hint:
                messages.warning(request, f"Your email domain looks unusual. Did you mean @{hint}? "
                                          "It was saved as entered; edit it again if it is a typo.")
            messages.success(request, 'Your profile has been updated successfully.')
            return redirect('std_profile')
        messages.error(request, 'Please correct the highlighted fields and try again.')
    else:
        form = StudentProfileForm(student=student, initial={
            'first_name': student.F_Name or user.first_name,
            'last_name': student.L_Name or user.last_name,
            'father_name': student.FatherName,
            'email': user.email,
            'contact_info': student.Contact_Info,
            'department': student.Department,
            'address': student.Address,
        })
        # A student without a hostel still sees their profile; the admin assigns the room.
        if student.Hostel_ID is None or student.Room_ID is None:
            messages.warning(request, "You have not been assigned a hostel room yet. "
                                      "The University Admin will allocate one (Assign Hostel).")

    room = student.Room_ID
    occupancy = None
    if room is not None:
        occupied = room.Students_Alloted or 0
        capacity = room.Capacity or 0
        occupancy = {
            'occupied': occupied,
            'capacity': capacity,
            'free': max(capacity - occupied, 0),
            'is_full': capacity > 0 and occupied >= capacity,
            'percent': int(min(occupied / capacity, 1) * 100) if capacity else 0,
        }

    remaining_fee = student.calculate_remaining_fee()
    fee_status_display = dict(Student.PAYMENT_STATUS_CHOICES).get(student.fee_status, student.fee_status)

    # This month's mess fee summary (same approach as the student dashboard)
    today = timezone.now().date()
    first_day = today.replace(day=1)
    last_day = (first_day.replace(year=first_day.year + 1, month=1) if first_day.month == 12
                else first_day.replace(month=first_day.month + 1)) - timezone.timedelta(days=1)
    total_mess_cost = sum(r.price_charged for r in MessAttendance.objects.filter(
        student=student, date__range=[first_day, last_day], is_present=True))
    total_paid = sum(p.amount for p in MessPaymentRequest.objects.filter(
        student=student, request_date__date__range=[first_day, last_day], status='APPROVED'))

    context = {
        'student': student,
        'form': form,
        'photo_max_mb': PROFILE_PHOTO_MAX_MB,
        'room': room,
        'occupancy': occupancy,
        'fee_status_display': fee_status_display,
        'remaining_fee': remaining_fee,
        'mess_fee_status': {
            'total_cost': total_mess_cost,
            'total_paid': total_paid,
            'remaining_due': total_mess_cost - total_paid if total_paid < total_mess_cost else 0,
        },
        'edit_mode': request.method == 'POST',  # reopen the form when a save failed
    }
    return render(request, 'user_auth/std_profile.html', context)


# ===========================
# List All Hostels
# Add a Hostel and its Rooms
# Add a Hostel and its Rooms
# Edit Hostel Information
# Delete Hostel
# ===========================


def _allocation_students(user):
    """Students this user may allocate: everyone for management; for a Warden, the students in
    their hostels plus the pool of students who have no hostel or room yet."""
    qs = Student.objects.select_related('Hostel_ID', 'Room_ID', 'user')
    if roles.get_user_role(user) == roles.WARDEN:
        qs = qs.filter(Q(Hostel_ID__in=roles.warden_hostel_ids(user)) |
                       Q(Hostel_ID__isnull=True, Room_ID__isnull=True))
    return qs


def assign_hostel(request):
    """Room Allocation: assign, move or remove students (Platform Owner, University Admin, Warden).

    GET  lists students (unassigned first), the hostel -> room picker (only rooms with a free
         bed) and an occupancy grid of every room the user manages. ?student=<id> preselects.
    POST validates on the server, moves the student, updates both rooms' occupancy, creates or
         re-prices the 8 semester installments and notifies the student and staff.
    A Warden only sees and fills rooms in their assigned hostels.
    """
    import json
    from .allocation import AllocationError, allocate_student, room_semester_price
    from .validation import FormValidator

    hostels = scope_queryset(request.user, Hostel.objects.all(), 'Hostel_ID').order_by('Hostel_Name')
    students = _allocation_students(request.user)
    is_warden = roles.get_user_role(request.user) == roles.WARDEN
    base_url = reverse('warden_assign_student') if is_warden else reverse('assign_hostel')

    if request.method == 'POST':
        v = FormValidator(request.POST)
        student_id = v.integer('student_id', 'Student', min_value=1)
        hostel_id = v.integer('hostel_id', 'Hostel', min_value=1)
        room_id = v.integer('room_id', 'Room', min_value=1)
        notes = v.text('notes', 'Notes', required=False, max_length=300)
        student = students.filter(pk=student_id).first() if student_id else None
        hostel = hostels.filter(pk=hostel_id).first() if hostel_id else None
        room = Room.objects.filter(pk=room_id).select_related('Hostel_ID').first() if room_id else None
        if v.ok:
            if student is None:
                v.error("The selected student was not found, or is not in your hostels.")
            if hostel is None:
                v.error("The selected hostel was not found, or is not one of your hostels.")
            if room is None:
                v.error("The selected room was not found.")
            elif hostel is not None and room.Hostel_ID_id != hostel.pk:
                v.error(f"Room {room.Room_No} does not belong to {hostel.Hostel_Name}.")
        if v.ok:
            previous_room = student.Room_ID
            try:
                changed = allocate_student(student, room)
            except AllocationError as exc:
                v.error(f"{exc} Choose a room with a free bed.")
            else:
                room = student.Room_ID
                if changed:
                    moved = previous_room is not None
                    details = (f"{student.Registration_Number}: "
                               + (f"room {previous_room.Room_No} -> " if moved else "")
                               + f"{hostel.Hostel_Name} room {room.Room_No} "
                               + f"({room.Students_Alloted}/{room.Capacity})"
                               + (f". Notes: {notes}" if notes else ""))
                    log_action(request, 'room_moved' if moved else 'room_allocated',
                               target_user=student.user, details=details)
                    notify.notify_room_allocation(student, actor=request.user, previous_room=previous_room)
                    messages.success(request, (
                        f"{student.F_Name} {student.L_Name} moved from room {previous_room.Room_No} to room {room.Room_No}."
                        if moved else
                        f"{student.F_Name} {student.L_Name} assigned to {hostel.Hostel_Name}, room {room.Room_No}."
                    ) + f" Occupancy {room.Students_Alloted}/{room.Capacity}. Fee: Rs {student.room_price:,.0f} per semester.")
                else:
                    messages.info(request, f"{student.F_Name} {student.L_Name} is already in room {room.Room_No}. "
                                           "Fees were re-checked.")
                return redirect(f"{base_url}?student={student.pk}&show=all")
        v.flash(request)
        return redirect(f"{base_url}?student={student_id or ''}&show=all")

    query = (request.GET.get('q') or '').strip()
    show = request.GET.get('show', 'unassigned')
    listed = students
    if query:
        listed = listed.filter(Q(F_Name__icontains=query) | Q(L_Name__icontains=query) |
                               Q(Registration_Number__icontains=query) | Q(user__email__icontains=query))
    if show == 'unassigned':
        listed = listed.filter(Q(Room_ID__isnull=True) | Q(Hostel_ID__isnull=True))
    listed = listed.order_by('Room_ID', 'F_Name', 'L_Name')
    page_obj = Paginator(listed, 15).get_page(request.GET.get('page'))

    selected_student = None
    selected_id = request.GET.get('student')
    if selected_id and str(selected_id).isdigit():
        selected_student = students.filter(pk=int(selected_id)).first()

    rooms = list(Room.objects.filter(Hostel_ID__in=hostels).select_related('Hostel_ID', 'room_type_info')
                 .prefetch_related('students').order_by('Hostel_ID__Hostel_Name', 'Floor_No', 'Room_No'))
    room_data = []
    for room in rooms:
        free = max(0, room.Capacity - room.Students_Alloted)
        is_current = selected_student is not None and selected_student.Room_ID_id == room.pk
        room.free_beds = free
        room.state = 'full' if free <= 0 else ('empty' if room.Students_Alloted <= 0 else 'partial')
        if free <= 0 and not is_current:
            continue
        room_data.append({
            'id': room.pk, 'hostel': room.Hostel_ID_id, 'no': room.Room_No, 'type': room.Room_Type,
            'floor': room.Floor_No, 'free': free, 'capacity': room.Capacity, 'used': room.Students_Alloted,
            'price': float(room_semester_price(room)), 'current': is_current,
            'occupants': [f"{s.F_Name} {s.L_Name}" for s in room.students.all()],
        })

    grid_hostel = request.GET.get('grid')
    grid = []
    for hostel in hostels:
        if grid_hostel and str(hostel.pk) != grid_hostel:
            continue
        hostel_rooms = [r for r in rooms if r.Hostel_ID_id == hostel.pk]
        beds = sum(r.Capacity for r in hostel_rooms)
        used = sum(min(r.Students_Alloted, r.Capacity) for r in hostel_rooms)
        grid.append({'hostel': hostel, 'rooms': hostel_rooms, 'beds': beds, 'used': used,
                     'full': sum(1 for r in hostel_rooms if r.state == 'full'),
                     'partial': sum(1 for r in hostel_rooms if r.state == 'partial'),
                     'empty': sum(1 for r in hostel_rooms if r.state == 'empty')})

    total_beds = sum(r.Capacity for r in rooms)
    used_beds = sum(min(r.Students_Alloted, r.Capacity) for r in rooms)
    context = {
        'hostels': hostels,
        'page_obj': page_obj,
        'query': query,
        'show': show,
        'selected_student': selected_student,
        'room_data_json': json.dumps(room_data),
        'grid': grid,
        'grid_hostel': grid_hostel or '',
        'is_warden_view': is_warden,
        'stats': {
            'unassigned': students.filter(Q(Room_ID__isnull=True) | Q(Hostel_ID__isnull=True)).count(),
            'students': students.count(),
            'free_beds': max(0, total_beds - used_beds),
            'occupancy': round(used_beds * 100 / total_beds) if total_beds else 0,
        },
    }
    return render(request, 'hostel_management/assign_hostel.html', context)


def unassign_student_room(request, student_id):
    """Remove a student from their room (POST only). Staff; a Warden only in their hostels."""
    from .allocation import unassign_student

    base_url = reverse('warden_assign_student') if roles.get_user_role(request.user) == roles.WARDEN \
        else reverse('assign_hostel')
    if request.method != 'POST':
        return redirect(base_url)
    student = get_object_or_404(Student.objects.select_related('Room_ID', 'Hostel_ID', 'user'), pk=student_id)
    if not can_access_student(request.user, student):
        return forbidden(request, message="You can only manage students in your assigned hostels.")
    if student.Room_ID_id is None:
        messages.info(request, f"{student.F_Name} {student.L_Name} has no room to remove.")
        return redirect(f"{base_url}?student={student.pk}&show=all")
    notes = (request.POST.get('notes') or '').strip()[:300]
    room = unassign_student(student)
    room.refresh_from_db()
    log_action(request, 'room_unassigned', target_user=student.user,
               details=f"{student.Registration_Number}: left {room.Hostel_ID.Hostel_Name} room {room.Room_No} "
                       f"({room.Students_Alloted}/{room.Capacity})" + (f". Notes: {notes}" if notes else ""))
    notify.notify_room_unassigned(student, room, actor=request.user)
    messages.success(request, f"{student.F_Name} {student.L_Name} was removed from room {room.Room_No}. "
                              f"Occupancy {room.Students_Alloted}/{room.Capacity}.")
    return redirect(f"{base_url}?student={student.pk}&show=all")

def list_hostels(request):
    # Fetch all hostel objects from the database and order by Hostel_ID
    hostels = scope_queryset(request.user, Hostel.objects.all(), 'Hostel_ID').order_by('Hostel_ID')
    warn_no_hostels(request)

    # Pagination logic: Display 10 hostels per page
    paginator = Paginator(hostels, 10)
    page_number = request.GET.get('page')  # Get the page number from the URL
    page_obj = paginator.get_page(page_number)

    # Get room types and their prices
    room_types = RoomType.objects.all()
    room_type_prices = {}
    for rt in room_types:
        room_type_prices[rt.type_name] = rt.price
    
    # Add room prices for each hostel to the context
    for hostel in page_obj:
        # Default prices if not found in database
        hostel.room_prices = {
            'One_Seater': room_type_prices.get('One Seater', 12000),
            'Two_Seater': room_type_prices.get('Two Seater', 10000),
            'Three_Seater': room_type_prices.get('Three Seater', 9000),
            'Four_Seater': room_type_prices.get('Four Seater', 8000),
            'Five_Seater': room_type_prices.get('Five Seater', 7500),
            'Six_Seater': room_type_prices.get('Six Seater', 7000),
            'Seven_Seater': room_type_prices.get('Seven Seater', 6500),
            'Eight_Seater': room_type_prices.get('Eight Seater', 6000),
            'Nine_Seater': room_type_prices.get('Nine Seater', 5500),
            'Ten_Seater': room_type_prices.get('Ten Seater', 5000)
        }

    # Prepare context data for rendering the template
    context = {
        'page_obj': page_obj,  # Paginated hostels
    }
    
    return render(request, 'hostel_management/list_hostels.html', context)

def view_hostel_rooms(request, hostel_id):
    # Fetch the hostel
    hostel = get_object_or_404(Hostel, Hostel_ID=hostel_id)
    if not can_access_hostel(request.user, hostel.Hostel_ID):
        return forbidden(request, message="You are not assigned to this residence.")
    
    # Check if we need to auto-generate rooms (no rooms exist for this hostel)
    rooms_count = Room.objects.filter(Hostel_ID=hostel).count()

    # Add this mapping to convert word numbers to integers
    word_to_number = {
        'One': 1,
        'Two': 2,
        'Three': 3,
        'Four': 4, 
        'Five': 5,
        'Six': 6,
        'Seven': 7,
        'Eight': 8,
        'Nine': 9,
        'Ten': 10
    }
    
    # If no rooms exist and user requested to create them
    if rooms_count == 0 and request.GET.get('generate_rooms') == 'true':
        # Get room types from database
        room_types = RoomType.objects.all()
        room_type_dict = {rt.type_name: rt for rt in room_types}
        
        # Map hostel field names to Room_Type values
        field_to_room_type = {
            'One_Seater_Rooms': 'One Seater',
            'Two_Seater_Rooms': 'Two Seater',
            'Three_Seater_Rooms': 'Three Seater',
            'Four_Seater_Rooms': 'Four Seater',
            'Five_Seater_Rooms': 'Five Seater',
            'Six_Seater_Rooms': 'Six Seater',
            'Seven_Seater_Rooms': 'Seven Seater',
            'Eight_Seater_Rooms': 'Eight Seater',
            'Nine_Seater_Rooms': 'Nine Seater',
            'Ten_Seater_Rooms': 'Ten Seater',
        }
        
        # Create list of rooms to create in bulk
        floor_mappings = {
            'One Seater': 1, 
            'Two Seater': 1,
            'Three Seater': 2,
            'Four Seater': 2,
            'Five Seater': 3,
            'Six Seater': 3,
            'Seven Seater': 4,
            'Eight Seater': 4,
            'Nine Seater': 5,
            'Ten Seater': 5,
        }
        
        # Initialize room number counter - starting from 1
        room_counter = 1
        
        # Create room objects for each type
        rooms_to_create = []
        for field, room_type in field_to_room_type.items():
            num_rooms = getattr(hostel, field)
            
            # Skip if no rooms of this type
            if num_rooms == 0:
                continue
                
            # Get appropriate room type object
            room_type_obj = room_type_dict.get(room_type)
            floor = floor_mappings.get(room_type, None)  # Keep track of floor for location info
            
            if floor is None:
                continue  # Skip room creation if no valid floor mapping found
            
            # Get capacity number from the room type string
            capacity_word = room_type.split()[0]  # e.g., "One" from "One Seater"
            capacity = word_to_number.get(capacity_word, 1)  # Default to 1 if not found
            
            # Create each room of this type
            for i in range(num_rooms):
                # Generate sequential room number (1, 2, 3...)
                base_room_no = str(room_counter)
                
                # Find the next available room number by incrementing until a unique one is found
                while Room.objects.filter(Room_No=base_room_no).exists():
                    room_counter += 1
                    base_room_no = str(room_counter)
                
                # Create room object with numeric capacity
                new_room = Room(
                    Room_Type=room_type,
                    Capacity=capacity,
                    Location=f"Floor {floor}",
                    Room_No=base_room_no,
                    Floor_No=floor,
                    Students_Alloted=0,
                    Hostel_ID=hostel,
                    room_type_info=room_type_obj
                )
                rooms_to_create.append(new_room)
                room_counter += 1
        
        # Instead of bulk_create (which would fail if any room has a duplicate number),
        # create rooms one by one with error handling
        created_rooms = 0
        for room in rooms_to_create:
            try:
                room.save()
                created_rooms += 1
            except IntegrityError:
                # If we encounter a duplicate room number, we'll skip it
                continue
                
        if created_rooms > 0:
            messages.success(request, f"{created_rooms} rooms created successfully for {hostel.Hostel_Name}!")
        else:
            messages.warning(request, f"No rooms could be created. Room numbers may already exist.")
        
        # Redirect to remove the generate_rooms parameter from URL
        return redirect('view_hostel_rooms', hostel_id=hostel_id)
    
    # Get search query and selected room type from request
    search_query = request.GET.get('search', '')
    selected_room_type = request.GET.get('room_type', '')
    
    # Get all rooms for this hostel
    rooms = Room.objects.filter(Hostel_ID=hostel).prefetch_related('students')
    
    # Apply room type filter if selected
    if selected_room_type:
        rooms = rooms.filter(Room_Type__icontains=selected_room_type)
    
    # Apply search if provided
    if search_query:
        rooms = rooms.filter(
            Q(Room_No__icontains=search_query) |
            Q(Room_Type__icontains=search_query) |
            Q(Location__icontains=search_query)
        )
    
    # Calculate room statistics
    for room in rooms:
        # Get all students for this room
        room.allocated_students = room.students.all().values(
            'Student_ID',
            'F_Name',
            'L_Name',
            'Department',
            'fee_status'
        )
        
        # Update Students_Alloted field if needed
        students_count = room.students.count()
        if room.Students_Alloted != students_count:
            room.Students_Alloted = students_count
            room.save()
        
        # We don't need to set remaining_capacity manually since it's a property
        # that will be calculated automatically when accessed in the template

    # Calculate room type distribution
    room_counts = []
    room_types = {}
    
    for room in rooms:
        if room.Room_Type in room_types:
            room_types[room.Room_Type] += 1
        else:
            room_types[room.Room_Type] = 1
    
    # Calculate percentages for chart
    total_rooms = rooms.count()  # Use actual count instead of hostel.No_Of_Rooms
    if total_rooms > 0:
        for room_type, count in room_types.items():
            percentage = (count / total_rooms) * 100
            room_counts.append({
                'type': room_type,
                'count': count,
                'percentage': percentage
            })
    
    # Sort room counts by room type
    room_counts.sort(key=lambda x: x['type'])
    
    # Calculate overall capacity of the hostel based on actual rooms
    total_capacity = sum(room.Capacity for room in rooms)
    hostel.capacity = total_capacity
    
    # Update No_Of_Students based on actual student allocations if needed
    actual_students_count = sum(room.students.count() for room in rooms)
    
    # Calculate occupancy rate based on actual data
    if total_capacity > 0:
        hostel.occupancy_rate = min(100, (actual_students_count / total_capacity) * 100)
    else:
        hostel.occupancy_rate = 0
    
    context = {
        'hostel': hostel,
        'rooms': rooms,
        'search_query': search_query,
        'room_counts': room_counts,
        'has_no_rooms': rooms_count == 0,
        'selected_room_type': selected_room_type,
        'actual_students_count': actual_students_count,
    }
    
    return render(request, 'hostel_management/view_hostel_rooms.html', context)


def add_hostel(request):
    from .allocation import DEFAULT_ROOM_PRICES, ensure_room_types
    from .validation import FormValidator

    if request.method == "POST":
        v = FormValidator(request.POST)
        hostel_name = v.text("hostel_name", "Hostel name", max_length=255, min_length=3)
        no_of_rooms = v.integer("no_of_rooms", "Number of rooms", min_value=1, max_value=5000)
        no_of_students = v.integer("no_of_students", "Student capacity", min_value=300, max_value=20000)

        seat_types = ['one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten']
        labels = ['One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine', 'Ten']
        counts, prices = {}, {}
        for key, label in zip(seat_types, labels):
            counts[key] = v.integer(f"{key}_seater", f"{label}-seater rooms", required=False, min_value=0, max_value=5000, default=0) or 0
            prices[key] = v.integer(f"{key}_seater_price", f"{label}-seater price", required=False, min_value=0,
                                    max_value=10_000_000, default=DEFAULT_ROOM_PRICES[f"{label} Seater"])
            if prices[key] is None:
                prices[key] = DEFAULT_ROOM_PRICES[f"{label} Seater"]
        if v.ok:
            total_rooms = sum(counts.values())
            total_beds = sum(counts[key] * (i + 1) for i, key in enumerate(seat_types))
            if total_rooms != no_of_rooms:
                v.error(f"The room types add up to {total_rooms} rooms, but Number of rooms is {no_of_rooms}.")
            if total_beds < no_of_students:
                messages.warning(request, f"Note: these rooms provide {total_beds} beds, fewer than the student "
                                          f"capacity of {no_of_students}. Add more rooms later if needed.")
        if not v.ok:
            v.flash(request)
            return render(request, 'hostel_management/add_hostel.html',
                          {'room_types': ensure_room_types().values(), 'form_data': request.POST})

        one_seater, two_seater, three_seater, four_seater, five_seater = (counts[k] for k in seat_types[:5])
        six_seater, seven_seater, eight_seater, nine_seater, ten_seater = (counts[k] for k in seat_types[5:])
        one_seater_price, two_seater_price, three_seater_price, four_seater_price, five_seater_price = (prices[k] for k in seat_types[:5])
        six_seater_price, seven_seater_price, eight_seater_price, nine_seater_price, ten_seater_price = (prices[k] for k in seat_types[5:])

        # Validate if the hostel name is unique
        if Hostel.objects.filter(Hostel_Name=hostel_name).exists():
            messages.error(request, "Hostel name already exists!")
            return redirect("add_hostel")
        
        # Validate minimum students requirement
        if no_of_students < 300:
            messages.error(request, "The hostel must have capacity for at least 300 students.")
            return redirect("add_hostel")
        
        # Create a new hostel instance
        try:
            hostel = Hostel.objects.create(
                Hostel_Name=hostel_name,
                No_Of_Rooms=no_of_rooms,
                No_Of_Students=no_of_students,
                One_Seater_Rooms=one_seater,
                Two_Seater_Rooms=two_seater, 
                Three_Seater_Rooms=three_seater,
                Four_Seater_Rooms=four_seater,
                Five_Seater_Rooms=five_seater,
                Six_Seater_Rooms=six_seater,
                Seven_Seater_Rooms=seven_seater,
                Eight_Seater_Rooms=eight_seater,
                Nine_Seater_Rooms=nine_seater,
                Ten_Seater_Rooms=ten_seater,
                One_Seater_Price=one_seater_price, Two_Seater_Price=two_seater_price,
                Three_Seater_Price=three_seater_price, Four_Seater_Price=four_seater_price,
                Five_Seater_Price=five_seater_price, Six_Seater_Price=six_seater_price,
                Seven_Seater_Price=seven_seater_price, Eight_Seater_Price=eight_seater_price,
                Nine_Seater_Price=nine_seater_price, Ten_Seater_Price=ten_seater_price,
            )
        except ValidationError as e:
            messages.error(request, str(e))
            return redirect("add_hostel")
        
        # Get all room types (created on first use, so rooms are always generated)
        room_type_mapping = ensure_room_types()
        
        # Create or update room types with prices
        room_types_with_prices = [
            {"name": "One Seater", "count": one_seater, "price": one_seater_price},
            {"name": "Two Seater", "count": two_seater, "price": two_seater_price},
            {"name": "Three Seater", "count": three_seater, "price": three_seater_price},
            {"name": "Four Seater", "count": four_seater, "price": four_seater_price},
            {"name": "Five Seater", "count": five_seater, "price": five_seater_price},
            {"name": "Six Seater", "count": six_seater, "price": six_seater_price},
            {"name": "Seven Seater", "count": seven_seater, "price": seven_seater_price},
            {"name": "Eight Seater", "count": eight_seater, "price": eight_seater_price},
            {"name": "Nine Seater", "count": nine_seater, "price": nine_seater_price},
            {"name": "Ten Seater", "count": ten_seater, "price": ten_seater_price}
        ]
        
        # Update room type prices in database
        for room_type_data in room_types_with_prices:
            room_type_name = room_type_data["name"]
            room_type_price = room_type_data["price"]
            
            # Get or create the room type
            room_type_obj = room_type_mapping.get(room_type_name)
            if room_type_obj:
                # Update the price
                room_type_obj.price = room_type_price
                room_type_obj.save()
        
        # Start room numbers from 101 (first floor, first room)
        room_counter = 101
        created_rooms = 0
        
        # Loop through each room type and create corresponding rooms
        for room_type_data in room_types_with_prices:
            room_type_name = room_type_data["name"]
            count = room_type_data["count"]
            price = room_type_data["price"]
            
            if count > 0:
                room_type_obj = room_type_mapping.get(room_type_name)
                
                # Skip if room type not found in database
                if not room_type_obj:
                    continue
                
                for i in range(count):
                    # Calculate floor based on rooms (every 20 rooms is a new floor)
                    floor_no = (created_rooms // 20) + 1
                    
                    # Assign room number: floor number * 100 + room sequence on floor
                    room_no = f"{floor_no}{(created_rooms % 20) + 1:02d}"
                    
                    # Ensure the room number is unique
                    while Room.objects.filter(Room_No=room_no).exists():
                        created_rooms += 1
                        floor_no = (created_rooms // 20) + 1
                        room_no = f"{floor_no}{(created_rooms % 20) + 1:02d}"
                    
                    # Create the room and associate it with the hostel
                    Room.objects.create(
                        Room_Type=room_type_name,
                        Capacity=room_type_obj.capacity,
                        Location=f"{hostel.Hostel_Name}, Floor {floor_no}",
                        Room_No=room_no,
                        Floor_No=floor_no,
                        Students_Alloted=0,
                        Hostel_ID=hostel,
                        room_type_info=room_type_obj,
                        Price=price  # Add the price to the room
                    )
                    
                    created_rooms += 1
        
        # Display success message and redirect to the list of hostels
        portal.hostel_changed(hostel, 'added', actor=request.user)
        messages.success(request, f"Hostel '{hostel_name}' with {created_rooms} rooms created successfully!")
        return redirect("list_hostels")
    
    # If GET request, fetch all room types to populate the form
    room_types = ensure_room_types().values()
    context = {'room_types': room_types}
    
    # Render the hostel creation form
    return render(request, 'hostel_management/add_hostel.html', context)

def edit_hostel(request, hostel_id):
    """Rename a hostel, change its student capacity and its per-semester room prices.

    Room counts are fixed once rooms are generated (add or remove rooms on the Rooms
    page), so they are shown read-only here. A price change re-prices that hostel's
    rooms of the type; students' unpaid installments follow on their next allocation."""
    from .allocation import DEFAULT_ROOM_PRICES
    from .validation import FormValidator

    hostel = get_object_or_404(Hostel, Hostel_ID=hostel_id)
    types = [('One', 1), ('Two', 2), ('Three', 3), ('Four', 4), ('Five', 5),
             ('Six', 6), ('Seven', 7), ('Eight', 8), ('Nine', 9), ('Ten', 10)]
    rows = []
    for label, seats in types:
        count = getattr(hostel, f'{label}_Seater_Rooms') or 0
        price = getattr(hostel, f'{label}_Seater_Price') or 0
        if not price:
            room = hostel.room_set.filter(Room_Type=f'{label} Seater', Price__gt=0).first()
            price = room.Price if room else DEFAULT_ROOM_PRICES[f'{label} Seater']
        rows.append({'label': label, 'key': label.lower(), 'seats': seats, 'count': count, 'price': price})
    beds = sum(hostel.room_set.values_list('Capacity', flat=True))
    occupied = sum(hostel.room_set.values_list('Students_Alloted', flat=True))

    if request.method == 'POST':
        v = FormValidator(request.POST)
        name = v.text('hostel_name', 'Hostel name', max_length=255, min_length=3)
        capacity = v.integer('no_of_students', 'Student capacity', min_value=300, max_value=20000)
        new_prices = {}
        for r in rows:
            new_prices[r['label']] = v.integer(f"{r['key']}_seater_price", f"{r['label']}-seater price",
                                               required=False, min_value=0, max_value=10_000_000, default=None)
        if v.ok:
            if Hostel.objects.filter(Hostel_Name__iexact=name).exclude(pk=hostel.pk).exists():
                v.error("Another hostel already uses this name.")
            if capacity < occupied:
                v.error(f"Student capacity cannot be below the {occupied} students already living here.")
        if not v.ok:
            v.flash(request)
            return render(request, 'hostel_management/edit_hostel.html',
                          {'hostel': hostel, 'rows': rows, 'beds': beds, 'occupied': occupied, 'form_data': request.POST})
        with transaction.atomic():
            hostel.Hostel_Name = name
            hostel.No_Of_Students = capacity
            for r in rows:
                price = new_prices[r['label']]
                if price is not None:
                    setattr(hostel, f"{r['label']}_Seater_Price", price)
                    hostel.room_set.filter(Room_Type=f"{r['label']} Seater").update(Price=price)
            hostel.No_Of_Rooms = hostel.total_rooms()
            try:
                hostel.save()
            except ValidationError as exc:
                transaction.set_rollback(True)
                messages.error(request, ' '.join(exc.messages))
                return redirect('edit_hostel', hostel_id=hostel.pk)
        log_action(request, 'hostel_updated', details=f"{hostel.Hostel_Name} (capacity {capacity})")
        portal.hostel_changed(hostel, 'updated', actor=request.user)
        messages.success(request, f"Hostel '{hostel.Hostel_Name}' updated successfully!")
        return redirect('list_hostels')

    return render(request, 'hostel_management/edit_hostel.html',
                  {'hostel': hostel, 'rows': rows, 'beds': beds, 'occupied': occupied})

def delete_hostel(request, hostel_id):
    """Delete a hostel and its rooms (Platform Owner / University Admin, POST only).

    Refused while students still live there, so nobody silently loses their room."""
    hostel = get_object_or_404(Hostel, Hostel_ID=hostel_id)
    if request.method != 'POST':
        return redirect('list_hostels')
    residents = Student.objects.filter(Q(Hostel_ID=hostel) | Q(Room_ID__Hostel_ID=hostel)).distinct().count()
    if residents:
        messages.error(request, f"{hostel.Hostel_Name} still has {residents} student(s). "
                                "Move or remove them in Room Allocation before deleting the hostel.")
        return redirect('list_hostels')
    portal.hostel_changed(hostel, 'deleted', actor=request.user)
    log_action(request, 'hostel_deleted', details=hostel.Hostel_Name)
    name = hostel.Hostel_Name
    hostel.delete()
    messages.success(request, f"Hostel {name} and its rooms were deleted.")
    return redirect('list_hostels')


# ===========================
# Add Room Function
# List Rooms Function
# Edit Room Function
# Delete Room Function
# ===========================

from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.db import IntegrityError
from django.core.exceptions import ValidationError
import re

import re
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.db.models import Q
from .models import Room, Hostel  # Make sure to import your models

@login_required
def _room_form(request, room=None):
    """Validate the Add/Edit Room form. Returns (cleaned, errors) where errors maps a field to
    its message, so the template can show each one under its input."""
    from decimal import Decimal, InvalidOperation
    from .allocation import ROOM_TYPE_CAPACITY

    post = request.POST
    errors = {}
    data = {k: (post.get(k) or '').strip() for k in ('hostel_id', 'room_no', 'room_type', 'floor_no', 'location', 'price')}

    hostel = room.Hostel_ID if room is not None else None
    if room is None:
        if not data['hostel_id']:
            errors['hostel_id'] = "Please choose a hostel."
        else:
            hostel = Hostel.objects.filter(pk=data['hostel_id']).first() if data['hostel_id'].isdigit() else None
            if hostel is None:
                errors['hostel_id'] = "That hostel no longer exists."

    room_no = data['room_no'].upper()
    data['room_no'] = room_no
    if not room_no:
        errors['room_no'] = "Room number is required."
    elif len(room_no) > 10:
        errors['room_no'] = "Room number can be at most 10 characters."
    elif not re.match(r'^[A-Za-z0-9-]+$', room_no):
        errors['room_no'] = "Use letters, numbers and dashes only (for example A-101)."
    elif hostel is not None:
        clash = Room.objects.filter(Hostel_ID=hostel, Room_No__iexact=room_no)
        if room is not None:
            clash = clash.exclude(pk=room.pk)
        if clash.exists():
            errors['room_no'] = f"{hostel.Hostel_Name} already has a room {room_no}."

    capacity = ROOM_TYPE_CAPACITY.get(data['room_type'])
    if not data['room_type']:
        errors['room_type'] = "Please choose a room type."
    elif capacity is None:
        errors['room_type'] = "Choose one of the listed room types."
    elif room is not None:
        occupants = room.students.count()
        if capacity < occupants:
            errors['room_type'] = (f"A {data['room_type']} holds {capacity}, but {occupants} students live here. "
                                   "Move students out first (Room Allocation).")

    floor = None
    if not data['floor_no']:
        errors['floor_no'] = "Floor number is required."
    else:
        try:
            floor = int(data['floor_no'])
        except ValueError:
            errors['floor_no'] = "Floor number must be a whole number."
        else:
            if floor < 1:
                errors['floor_no'] = "Floor number must be 1 or higher."
            elif floor > 50:
                errors['floor_no'] = "Floor number can be at most 50."

    if not data['location']:
        errors['location'] = "Location is required."
    elif len(data['location']) > 100:
        errors['location'] = "Location can be at most 100 characters."

    price = None
    if data['price']:
        try:
            price = Decimal(data['price'].replace(',', ''))
        except InvalidOperation:
            errors['price'] = "Enter the price as a number, for example 9000."
        else:
            if price < 0 or price > 1000000:
                errors['price'] = "Price must be between 0 and 1,000,000."

    cleaned = {'hostel': hostel, 'room_no': room_no, 'room_type': data['room_type'], 'capacity': capacity,
               'floor': floor, 'location': data['location'], 'price': price}
    return cleaned, errors, data


def _room_form_context(request, room=None, data=None, errors=None, selected_hostel=None):
    from .allocation import ROOM_TYPE_CAPACITY, room_semester_price
    if data is None:
        if room is not None:
            data = {'room_no': room.Room_No, 'room_type': room.Room_Type, 'floor_no': room.Floor_No,
                    'location': room.Location, 'price': f"{room.Price:.0f}" if room.Price else ''}
        else:
            data = {'hostel_id': str(selected_hostel.pk) if selected_hostel else '', 'floor_no': '1'}
    return {
        'room': room,
        'hostel': room.Hostel_ID if room is not None else selected_hostel,
        'selected_hostel': selected_hostel,
        'hostels': Hostel.objects.all().order_by('Hostel_Name'),
        'room_types': list(ROOM_TYPE_CAPACITY.items()),
        'form_data': data,
        'errors': errors or {},
        'occupants': room.students.order_by('F_Name') if room is not None else [],
        'current_price': room_semester_price(room) if room is not None else None,
    }


def add_room(request):
    """Add a room (Platform Owner / University Admin only, enforced in urls.py)."""
    from .allocation import DEFAULT_ROOM_PRICES, ensure_room_types

    selected_hostel = None
    hostel_param = request.GET.get('hostel') or request.POST.get('hostel_id')
    if hostel_param and str(hostel_param).isdigit():
        selected_hostel = Hostel.objects.filter(pk=hostel_param).first()

    if request.method == 'POST':
        cleaned, errors, data = _room_form(request)
        if errors:
            return render(request, 'room_management/room_form.html',
                          _room_form_context(request, data=data, errors=errors, selected_hostel=selected_hostel),
                          status=400)
        hostel = cleaned['hostel']
        room_type_obj = ensure_room_types().get(cleaned['room_type'])
        price = cleaned['price']
        if price is None:
            price = (getattr(hostel, cleaned['room_type'].replace(' ', '_') + '_Price', 0)
                     or (room_type_obj.price if room_type_obj else 0)
                     or DEFAULT_ROOM_PRICES.get(cleaned['room_type'], 5000))
        try:
            room = Room.objects.create(
                Room_No=cleaned['room_no'], Room_Type=cleaned['room_type'], Capacity=cleaned['capacity'],
                Floor_No=cleaned['floor'], Location=cleaned['location'], Students_Alloted=0,
                Hostel_ID=hostel, room_type_info=room_type_obj, Price=price, is_available=True,
            )
        except IntegrityError:
            errors = {'room_no': f"{hostel.Hostel_Name} already has a room {cleaned['room_no']}."}
            return render(request, 'room_management/room_form.html',
                          _room_form_context(request, data=data, errors=errors, selected_hostel=selected_hostel),
                          status=400)
        log_action(request, 'room_added', details=f"{hostel.Hostel_Name} room {room.Room_No}")
        portal.room_changed(room, 'added', actor=request.user)
        messages.success(request, f"Room {room.Room_No} added to {hostel.Hostel_Name}.")
        return redirect('view_hostel_rooms', hostel_id=hostel.pk)

    return render(request, 'room_management/room_form.html',
                  _room_form_context(request, selected_hostel=selected_hostel))

def list_rooms(request):
    # Get all rooms with their related students
    rooms = scope_queryset(request.user, Room.objects.all(), 'Hostel_ID').prefetch_related('students')
    warn_no_hostels(request)
    
    # Get search query from GET parameters
    search_query = request.GET.get('search', '')
    
    if search_query:
        rooms = rooms.filter(
            Q(Room_No__icontains=search_query) |
            Q(Room_Type__icontains=search_query) |
            Q(Location__icontains=search_query)
        )
    
    # Calculate room statistics
    for room in rooms:
        room.allocated_students = room.students.all().values(
            'Student_ID',
            'F_Name',
            'L_Name',
            'Department',
            'fee_status'
        )
        
        # Make sure remaining_capacity is accessible
        # This is only needed if remaining_capacity is not already defined as a property on the Room model
        if not hasattr(room, 'remaining_capacity'):
            # Calculate remaining capacity as total capacity minus number of allocated students
            room.remaining_capacity = room.Capacity - room.allocated_students.count()
    
    context = {
        'rooms': rooms,
        'search_query': search_query,
    }
    
    return render(request, 'room_management/list_rooms.html', context)

@login_required
def edit_room(request, room_id):
    """Edit a room (Platform Owner / University Admin only, enforced in urls.py).

    Capacity comes from the room type and occupancy from the students actually in the room;
    neither can be typed in. A new price re-prices the occupants' unpaid installments.
    """
    from .allocation import allocate_student, ensure_room_types, refresh_room_availability

    room = get_object_or_404(Room.objects.select_related('Hostel_ID'), Room_ID=room_id)

    if request.method == 'POST':
        cleaned, errors, data = _room_form(request, room=room)
        if errors:
            return render(request, 'room_management/room_form.html',
                          _room_form_context(request, room=room, data=data, errors=errors), status=400)
        price_changed = cleaned['price'] is not None and cleaned['price'] != room.Price
        room.Room_No = cleaned['room_no']
        room.Room_Type = cleaned['room_type']
        room.Capacity = cleaned['capacity']
        room.Floor_No = cleaned['floor']
        room.Location = cleaned['location']
        room.room_type_info = ensure_room_types().get(cleaned['room_type'])
        if cleaned['price'] is not None:
            room.Price = cleaned['price']
        room.Students_Alloted = room.students.count()
        try:
            room.save()
        except IntegrityError:
            errors = {'room_no': f"{room.Hostel_ID.Hostel_Name} already has a room {cleaned['room_no']}."}
            return render(request, 'room_management/room_form.html',
                          _room_form_context(request, room=room, data=data, errors=errors), status=400)
        refresh_room_availability(room)
        if price_changed:
            for student in room.students.all():
                allocate_student(student, room)  # same room: only re-prices unpaid installments
        log_action(request, 'room_updated', details=f"{room.Hostel_ID.Hostel_Name} room {room.Room_No}")
        portal.room_changed(room, 'updated', actor=request.user)
        messages.success(request, f"Room {room.Room_No} updated.")
        return redirect('list_rooms')

    return render(request, 'room_management/room_form.html', _room_form_context(request, room=room))

def delete_room(request, room_id):
    room = get_object_or_404(Room, Room_ID=room_id)

    if request.method == 'POST':
        occupants = room.students.count()
        if occupants:
            messages.error(request, f"Room {room.Room_No} still has {occupants} student(s). "
                                    "Move them to another room before deleting it.")
            return redirect('list_rooms')
        portal.room_changed(room, 'deleted', actor=request.user)
        room.delete()
        messages.success(request, "Room deleted successfully!")
        return redirect('list_rooms')

    return render(request, 'room_management/delete_room_confirmation.html', {'room': room})


# ===========================#
# Function to compress image (already provided)
# ===========================#
def compress_image(image):
    """
    This function takes an image, compresses it to a maximum size of 200x200 pixels,
    and returns the compressed image as an InMemoryUploadedFile object for further use.
    """
    from PIL import Image
    from io import BytesIO
    from django.core.files.uploadedfile import InMemoryUploadedFile

    img = Image.open(image)
    img = img.convert('RGB')  # Convert image to RGB
    img.thumbnail((200, 200))  # Resize image maintaining aspect ratio
    
    output = BytesIO()
    img.save(output, format='JPEG')  # Save as JPEG
    output.seek(0)  # Move cursor to start
    import os
    name = os.path.splitext(os.path.basename(image.name or 'photo'))[0] + '.jpg'
    return InMemoryUploadedFile(output, 'ImageField', name, 'image/jpeg', output.getbuffer().nbytes, None)

# ===========================
# Add Student Function
# List Students Function
# View Student Function
# Edit Student Function
# Delete Student Function
# List All Students Function
# Export Students to CSV Function
# Export Students to PDF Function
# Bulk Fee Reminder Function
# ===========================

@login_required
def add_student(request):
    if request.method == "POST":
        from .allocation import allocate_student, AllocationError
        from .validation import FormValidator, parse_int
        v = FormValidator(request.POST)
        first_name = v.text("first_name", "First name", max_length=50)
        last_name = v.text("last_name", "Last name", max_length=50)
        email = v.email("email").lower()
        password = v.password("password")
        registration_number = v.text("registration_number", "Registration number", max_length=20, min_length=3)
        contact_info = v.phone("contact_info", "Contact number")
        address = v.text("address", "Address", max_length=500, min_length=3)
        department = v.text("department", "Department", max_length=100)
        father_name = v.text("father_name", "Father's name", max_length=50)
        initial_fee = v.decimal("initial_payment", "Initial payment", required=False, min_value=0, default=0)
        room = hostel = None
        room_id = parse_int(request.POST.get("room_id"))
        hostel_id = parse_int(request.POST.get("hostel_id"))
        if hostel_id is None:
            v.error("Please select a hostel.")
        else:
            hostel = Hostel.objects.filter(pk=hostel_id).first()
            if hostel is None:
                v.error("The selected hostel does not exist.")
        if room_id is None:
            v.error("Please select a room.")
        else:
            room = Room.objects.filter(pk=room_id).first()
            if room is None:
                v.error("The selected room does not exist.")
        if room and hostel and room.Hostel_ID_id != hostel.pk:
            v.error("The selected room does not belong to the selected hostel.")
        if room and room.Students_Alloted >= room.Capacity:
            v.error(f"Room {room.Room_No} is full.")
        if email and (User.objects.filter(username__iexact=email).exists() or User.objects.filter(email__iexact=email).exists()):
            v.error("A user with this email already exists.")
        if registration_number and Student.objects.filter(Registration_Number__iexact=registration_number).exists():
            v.error("A student with this registration number already exists.")
        if not v.ok:
            v.flash(request)
            return _render_add_student(request, posted=request.POST)

        profile_picture = request.FILES.get("profile_picture")
        if profile_picture:
            content_type = getattr(profile_picture, "content_type", "") or ""
            if not content_type.startswith("image/"):
                messages.error(request, "Profile picture must be an image file.")
                return _render_add_student(request, posted=request.POST)
            profile_picture = compress_image(profile_picture)

        try:
            with transaction.atomic():
                user = User.objects.create_user(
                    username=email, email=email, password=password,
                    first_name=first_name, last_name=last_name,
                )
                student = Student.objects.create(
                    user=user, F_Name=first_name, L_Name=last_name,
                    Contact_Info=contact_info, Address=address, Department=department,
                    FatherName=father_name, fee_status="NOT_PAID",
                    Registration_Number=registration_number, profile_picture=profile_picture,
                )
                allocate_student(student, room)
                student.refresh_from_db()
                room_price = student.room_price
                total_fee = student.total_fee
                if initial_fee and initial_fee > 0:
                    first_payment = Payment.objects.filter(Student_ID=student, Installment_Number=1).first()
                    if first_payment and initial_fee >= (first_payment.Amount_Due or 0):
                        first_payment.Amount_Paid = first_payment.Amount_Due
                        first_payment.Fee_Status = "PAID"
                        first_payment.Payment_Mode = "CASH"
                        first_payment.Payment_Date = timezone.now()
                        first_payment.save()
                        Payment.update_student_fee_status(student)
                    elif first_payment:
                        messages.warning(request, "The initial payment was less than the first installment, so it was not recorded. Record it from the student's fee page instead.")
                set_user_role(user, roles.STUDENT)
        except AllocationError as exc:
            messages.error(request, str(exc))
            return _render_add_student(request, posted=request.POST)

        log_action(request, 'student_admitted', target_user=user, details=f"{registration_number} -> room {room.Room_No}")
        notify.notify_student_admission(student, actor=request.user)

        messages.success(request, f"Student added successfully! Room fee per semester: Rs {room_price:,.0f}, total fee: Rs {total_fee:,.0f}")
        return redirect("list_students")

    return _render_add_student(request)


def _render_add_student(request, posted=None):
    """Add Student form. `posted` refills the fields (never the password) after a failed submit."""
    from .allocation import room_semester_price
    hostels = Hostel.objects.all().order_by('Hostel_Name')
    rooms = Room.objects.all().select_related('room_type_info', 'Hostel_ID').order_by('Room_No')

    room_data = []
    for room in rooms:
        price = room_semester_price(room)  # same rule allocate_student() uses
        capacity = int(room.Capacity or 0)
        alloted = int(room.Students_Alloted or 0)
        room_data.append({
            'pk': room.pk,
            'number': str(room.Room_No),
            'type': room.Room_Type or '',
            'capacity': capacity,
            'available': max(0, capacity - alloted),
            # Room.Price / RoomType.price are Decimals; JSON cannot encode Decimal, which
            # crashed GET /hostel/students/add/ with a 500. Send plain floats instead.
            'price': float(price or 0),
            'hostel_id': room.Hostel_ID.pk if room.Hostel_ID else None,
        })

    values = {}
    if posted is not None:
        values = {k: posted.get(k, '') for k in (
            'first_name', 'last_name', 'email', 'registration_number', 'contact_info', 'address',
            'department', 'father_name', 'hostel_id', 'room_id', 'initial_payment')}
    return render(request, 'student_management/add_student.html', {
        'hostels': hostels,
        'room_data': room_data,
        'values': values,
    })


@login_required
def list_students(request):
    search_query = request.GET.get('search', '')
    selected_hostel = request.GET.get('hostel', '')
    selected_department = request.GET.get('department', '')
    selected_fee_status = request.GET.get('fee_status', '')
    sort_by = request.GET.get('sort', 'id')  # Default sort by ID
    sort_direction = request.GET.get('direction', 'asc')  # Default ascending

    students = scope_queryset(request.user, Student.objects.all(), 'Hostel_ID').select_related('Room_ID', 'Hostel_ID', 'user')
    warn_no_hostels(request)

    if search_query:
        students = students.filter(
            Q(F_Name__icontains=search_query) |
            Q(L_Name__icontains=search_query) |
            Q(Registration_Number__icontains=search_query) |
            Q(user__email__icontains=search_query)
        )

    if selected_hostel:
        students = students.filter(Hostel_ID=selected_hostel)

    if selected_department:
        students = students.filter(Department=selected_department)

    if selected_fee_status:
        students = students.filter(fee_status=selected_fee_status)

    order_by_field = ''
    if sort_by == 'id':
        order_by_field = 'Student_ID'
    elif sort_by == 'name':
        order_by_field = 'F_Name'
    elif sort_by == 'email':
        order_by_field = 'user__email'
    elif sort_by == 'department':
        order_by_field = 'Department'
    elif sort_by == 'hostel':
        order_by_field = 'Hostel_ID__Hostel_Name'
    elif sort_by == 'fee_status':
        order_by_field = 'fee_status'
    elif sort_by == 'room_price':  # Add sorting by room price
        order_by_field = 'room_price'

    if sort_direction == 'desc' and order_by_field:
        order_by_field = f'-{order_by_field}'

    if order_by_field:
        students = students.order_by(order_by_field)

    for student in students:
        if not hasattr(student, 'room_price') or student.room_price == 0:
            if student.Room_ID:
                room = student.Room_ID
                student.room_price = room.Price if room.Price > 0 else (room.room_type_info.price if room.room_type_info else 0)
                Student.objects.filter(pk=student.pk).update(room_price=student.room_price)
        
        if hasattr(student, 'total_fee_amount'):
            student.total_fee = student.total_fee_amount
        else:
            student.total_fee = student.room_price
        
        if hasattr(student, 'total_paid_amount'):
            student.total_paid_amount = student.total_paid_amount
        else:
            payments = Payment.objects.filter(Student_ID=student.pk)
            student.total_paid_amount = payments.aggregate(Sum('Amount_Paid'))['Amount_Paid__sum'] or 0
        
        if hasattr(student, 'calculate_remaining_fee'):
            student.remaining_amount = student.calculate_remaining_fee()
        else:
            student.remaining_amount = max(0, student.total_fee - student.total_paid_amount)

    departments = Student.objects.values_list('Department', flat=True).distinct()
    hostels = Hostel.objects.all()

    total_students = students.count()
    fully_paid_count = sum(1 for student in students if student.fee_status == 'FULLY_PAID')
    not_paid_count = sum(1 for student in students if student.fee_status == 'NOT_PAID')
    partially_paid_count = sum(1 for student in students if student.fee_status == 'PARTIALLY_PAID')

    page = request.GET.get('page', 1)
    paginator = Paginator(students, 10)

    try:
        students = paginator.page(page)
    except PageNotAnInteger:
        students = paginator.page(1)
    except EmptyPage:
        students = paginator.page(paginator.num_pages)

    context = {
        'students': students,
        'search_query': search_query,
        'selected_hostel': selected_hostel,
        'selected_department': selected_department,
        'selected_fee_status': selected_fee_status,
        'sort_by': sort_by,
        'sort_direction': sort_direction,
        'departments': departments,
        'hostels': hostels,
        'total_students': total_students,
        'fully_paid_count': fully_paid_count,
        'not_paid_count': not_paid_count,
        'partially_paid_count': partially_paid_count
    }

    return render(request, 'student_management/list_students.html', context)

@login_required
def view_student(request, student_id):
    # Get the student object based on student_id
    student = get_object_or_404(Student, Student_ID=student_id)
    if not can_access_student(request.user, student):
        return forbidden(request, message="This student is not in a residence assigned to you.")

    return render(request, 'student_management/view_student.html', {'student': student})

@login_required
def export_students_csv(request):
    # Get the same filter parameters as in list_students view
    search_query = request.GET.get('search', '')
    selected_hostel = request.GET.get('hostel', '')
    selected_department = request.GET.get('department', '')
    selected_fee_status = request.GET.get('fee_status', '')
    
    # Apply the same filters as in the list view
    students = Student.objects.all().select_related('Room_ID', 'Hostel_ID', 'user')
    
    if search_query:
        students = students.filter(
            Q(F_Name__icontains=search_query) |
            Q(L_Name__icontains=search_query) |
            Q(Registration_Number__icontains=search_query) |
            Q(user__email__icontains=search_query)
        )
    
    if selected_hostel:
        students = students.filter(Hostel_ID=selected_hostel)
    
    if selected_department:
        students = students.filter(Department=selected_department)
    
    if selected_fee_status:
        students = students.filter(fee_status=selected_fee_status)
    
    # Create the HttpResponse object with CSV header
    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = 'attachment; filename="students_export.csv"'
    
    # Create CSV writer
    writer = csv.writer(response)
    
    # Write header row
    writer.writerow([
        'Student ID', 'Registration Number', 'First Name', 'Last Name', 
        'Email', 'Department', 'Room Number', 'Room Type', 'Hostel', 
        'Fee Status', 'Total Fee', 'Paid Amount', 'Due Amount'
    ])
    
    # Write data rows
    for student in students:
        # Calculate fees for this student
        total_fee = student.total_fee
        paid_amount = student.total_paid_amount
        remaining = student.calculate_remaining_fee()
        
        writer.writerow([
            student.Student_ID,
            student.Registration_Number,
            student.F_Name,
            student.L_Name,
            student.user.email,
            student.Department,
            student.Room_ID.Room_No if student.Room_ID else 'Not Assigned',
            student.Room_ID.Room_Type if student.Room_ID else 'N/A',
            student.Hostel_ID.Hostel_Name if student.Hostel_ID else 'N/A',
            student.get_fee_status_display(),
            total_fee,
            paid_amount,
            remaining
        ])

    portal.export('students (CSV)', actor=request.user)
    return response
@login_required
def export_students_pdf(request):
    # Get the same filter parameters as in list_students view
    search_query = request.GET.get('search', '')
    selected_hostel = request.GET.get('hostel', '')
    selected_department = request.GET.get('department', '')
    selected_fee_status = request.GET.get('fee_status', '')
    
    # Apply the same filters as in the list view
    students = Student.objects.all().select_related('Room_ID', 'Hostel_ID', 'user')
    
    if search_query:
        students = students.filter(
            Q(F_Name__icontains=search_query) |
            Q(L_Name__icontains=search_query) |
            Q(Registration_Number__icontains=search_query) |
            Q(user__email__icontains=search_query)
        )
    
    if selected_hostel:
        students = students.filter(Hostel_ID=selected_hostel)
    
    if selected_department:
        students = students.filter(Department=selected_department)
    
    if selected_fee_status:
        students = students.filter(fee_status=selected_fee_status)
    
    # Create a file-like buffer to receive PDF data
    buffer = BytesIO()
    
    # Create the PDF object, using the buffer as its "file"
    doc = SimpleDocTemplate(buffer, pagesize=letter)
    
    # Container for the 'Flowable' objects
    elements = []
    
    # Add title
    title_style = getSampleStyleSheet()["Title"]
    elements.append(Paragraph("University Administration Management System – Student Report", title_style))
    elements.append(Spacer(1, 12))
    
    # Add date and time
    date_style = getSampleStyleSheet()["Normal"]
    date_text = f"Generated on: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
    elements.append(Paragraph(date_text, date_style))
    elements.append(Spacer(1, 12))
    
    # Add filter information if any filters were applied
    if search_query or selected_hostel or selected_department or selected_fee_status:
        filter_info = []
        if search_query:
            filter_info.append(f"Search: {search_query}")
        if selected_hostel:
            hostel = Hostel.objects.get(pk=selected_hostel).Hostel_Name
            filter_info.append(f"Hostel: {hostel}")
        if selected_department:
            filter_info.append(f"Department: {selected_department}")
        if selected_fee_status:
            status_display = dict(PAYMENT_STATUS_CHOICES)[selected_fee_status]
            filter_info.append(f"Fee Status: {status_display}")
        
        filter_text = "Filters applied: " + ", ".join(filter_info)
        elements.append(Paragraph(filter_text, date_style))
        elements.append(Spacer(1, 12))
    
    # Create table data and style
    data = [
        ['ID', 'Student Name', 'Registration', 'Department', 'Room', 'Hostel', 'Fee Status', 'Total Fee', 'Paid', 'Due']
    ]
    
    # Add student data rows
    for student in students:
        total_fee = student.total_fee
        paid_amount = student.total_paid_amount
        remaining = student.calculate_remaining_fee()
        
        row = [
            str(student.Student_ID),
            f"{student.F_Name} {student.L_Name}",
            student.Registration_Number,
            student.Department,
            student.Room_ID.Room_No if student.Room_ID else 'N/A',
            student.Hostel_ID.Hostel_Name if student.Hostel_ID else 'N/A',
            student.get_fee_status_display(),
            f"Rs{total_fee}",
            f"Rs{paid_amount}",
            f"Rs{remaining}"
        ]
        data.append(row)
    
    # Create the table
    table = Table(data)
    
    # Add style to the table
    style = TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.grey),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
        ('ALIGN', (0, 0), (-1, 0), 'CENTER'),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, 0), 10),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 12),
        ('BACKGROUND', (0, 1), (-1, -1), colors.beige),
        ('TEXTCOLOR', (0, 1), (-1, -1), colors.black),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('FONTNAME', (0, 1), (-1, -1), 'Helvetica'),
        ('FONTSIZE', (0, 1), (-1, -1), 8),
        ('GRID', (0, 0), (-1, -1), 1, colors.black),
    ])
    table.setStyle(style)
    
    # Add the table to our elements list
    elements.append(table)
    
    # Add summary information
    elements.append(Spacer(1, 24))
    summary_style = getSampleStyleSheet()["Heading2"]
    elements.append(Paragraph("Summary", summary_style))
    elements.append(Spacer(1, 12))
    
    # Count student fee status for summary
    total_students = students.count()
    fully_paid_count = sum(1 for student in students if student.fee_status == 'FULLY_PAID')
    not_paid_count = sum(1 for student in students if student.fee_status == 'NOT_PAID')
    partially_paid_count = sum(1 for student in students if student.fee_status == 'PARTIALLY_PAID')
    
    summary_data = [
        ['Status', 'Count', 'Percentage'],
        ['Fully Paid', str(fully_paid_count), f"{fully_paid_count/total_students*100:.1f}%" if total_students else "0%"],
        ['Partially Paid', str(partially_paid_count), f"{partially_paid_count/total_students*100:.1f}%" if total_students else "0%"],
        ['Not Paid', str(not_paid_count), f"{not_paid_count/total_students*100:.1f}%" if total_students else "0%"],
        ['Total Students', str(total_students), "100%"]
    ]
    
    summary_table = Table(summary_data, colWidths=[100, 50, 80])
    summary_style = TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.grey),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
        ('ALIGN', (0, 0), (-1, 0), 'CENTER'),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, 0), 10),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 12),
        ('TEXTCOLOR', (0, 1), (-1, -1), colors.black),
        ('ALIGN', (1, 1), (-1, -1), 'CENTER'),
        ('FONTNAME', (0, 1), (-1, -1), 'Helvetica'),
        ('GRID', (0, 0), (-1, -1), 1, colors.black),
    ])
    summary_table.setStyle(summary_style)
    elements.append(summary_table)
    
    # Build the PDF document
    doc.build(elements)
    
    # Get the value of the BytesIO buffer and write it to the response
    pdf = buffer.getvalue()
    buffer.close()
    
    # Create and return the response
    response = HttpResponse(content_type='application/pdf')
    filename = f"students_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    response.write(pdf)

    portal.export('students (PDF)', actor=request.user)
    return response

@login_required
def bulk_fee_reminder(request):
    if request.method == "POST":
        # Get students with pending or unpaid fees
        students_to_remind = Student.objects.filter(
            Q(fee_status='NOT_PAID') | Q(fee_status='PARTIALLY_PAID')
        ).select_related('user', 'Room_ID', 'Hostel_ID')
        
        # Only the students ticked on the form (never "everyone" by accident)
        selected_students = [sid for sid in request.POST.getlist('selected_students') if str(sid).isdigit()]
        reminder_subject = (request.POST.get('reminder_subject') or '').strip()
        reminder_message = (request.POST.get('reminder_message') or '').strip()
        problems = []
        if not selected_students:
            problems.append("Select at least one student to remind.")
        if not reminder_subject:
            problems.append("Subject is required.")
        if len(reminder_message) < 20:
            problems.append("Message must be at least 20 characters.")
        if problems:
            for problem in problems:
                messages.error(request, problem)
            return redirect('bulk_fee_reminder')
        students_to_remind = students_to_remind.filter(Student_ID__in=selected_students)
        
        # Track successful and failed emails
        success_count = 0
        failed_emails = []
        
        # Send email to each selected student
        for student in students_to_remind:
            # In-app reminder first, so the student sees it even when email fails.
            portal.fee_reminder(student, actor=request.user)
            try:
                # Calculate fee information
                total_fee = student.total_fee
                paid_amount = student.total_paid_amount
                due_amount = student.calculate_remaining_fee()
                
                # Build personalized message
                personalized_message = reminder_message.replace('{name}', f"{student.F_Name} {student.L_Name}")
                personalized_message = personalized_message.replace('{total_fee}', str(total_fee))
                personalized_message = personalized_message.replace('{paid_amount}', str(paid_amount))
                personalized_message = personalized_message.replace('{due_amount}', str(due_amount))
                
                # Send email
                send_mail(
                    subject=reminder_subject,
                    message=personalized_message,
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    recipient_list=[student.user.email],
                    fail_silently=False,
                )
                
                # Log this reminder
                FeeReminder.objects.create(
                    student=student,
                    message=personalized_message,
                    sent_by=request.user
                )
                
                success_count += 1
                
            except Exception as e:
                failed_emails.append(f"{student.user.email} ({str(e)})")
        
        # Provide feedback to user
        if success_count > 0:
            messages.success(request, f"Successfully sent {success_count} fee reminders.")
        
        if failed_emails:
            messages.error(request, f"Failed to send reminders to {len(failed_emails)} students.")
            for failed in failed_emails[:5]:  # Show first 5 failures
                messages.error(request, f"Failed: {failed}")
            
            if len(failed_emails) > 5:
                messages.error(request, f"... and {len(failed_emails) - 5} more failures.")
        
        return redirect('list_students')
    
    else:  # GET request
        # Get students with pending or unpaid fees
        students_to_remind = Student.objects.filter(
            Q(fee_status='NOT_PAID') | Q(fee_status='PARTIALLY_PAID')
        ).select_related('user', 'Room_ID', 'Hostel_ID')
        
        # Calculate fee information for each student
        for student in students_to_remind:
            student.total_fee = getattr(student, "total_fee_amount", student.total_fee)
            student.total_paid_amount = student.total_paid_amount
            student.remaining_amount = student.calculate_remaining_fee()
        
        # Prepare default reminder message template
        default_message = """Dear {name},

This is a reminder that your hostel fee payment is due. Please find the details below:

Total Fee: Rs{total_fee}
Amount Paid: Rs{paid_amount}
Balance Due: Rs{due_amount}

Please make the payment at your earliest convenience to avoid any penalties.

Thank you,
University Administration"""
        
        return render(request, 'student_management/bulk_fee_reminder.html', {
            'students': students_to_remind,
            'default_message': default_message,
            'default_subject': 'Fee Payment Reminder'
        })

@login_required
def edit_student(request, student_id):
    student = get_object_or_404(Student, Student_ID=student_id)
    if not can_access_student(request.user, student):
        return forbidden(request, message="This student is not in a residence assigned to you.")
    warden_edit = is_warden(request.user)
    previous_room = student.Room_ID  # for the 'moved from' notification

    if request.method == 'POST':
        from .allocation import allocate_student, AllocationError
        from .validation import FormValidator, parse_int
        v = FormValidator(request.POST)
        first_name = v.text('first_name', 'First name', max_length=50)
        last_name = v.text('last_name', 'Last name', max_length=50)
        email = v.email('email').lower()
        contact_info = v.phone('contact_info', 'Contact number')
        address = v.text('address', 'Address', max_length=500, min_length=3)
        department = v.text('department', 'Department', max_length=100)
        father_name = v.text('father_name', "Father's name", max_length=50)
        new_registration_number = v.text('registration_number', 'Registration number', max_length=20, min_length=3)
        fee_status = None
        if not warden_edit:
            fee_status = v.choice('fee_status', 'Fee status', Student.PAYMENT_STATUS_CHOICES,
                                  required=False, default=student.fee_status)
        if new_registration_number and new_registration_number != student.Registration_Number and \
                Student.objects.filter(Registration_Number__iexact=new_registration_number).exclude(pk=student.pk).exists():
            v.error("The registration number already exists. Please choose a different one.")
        if email and student.user and User.objects.filter(email__iexact=email).exclude(pk=student.user.pk).exists():
            v.error("Another account already uses this email address.")

        room = Room.objects.select_related('Hostel_ID').filter(pk=parse_int(request.POST.get('room_id'), -1)).first()
        hostel = Hostel.objects.filter(pk=parse_int(request.POST.get('hostel_id'), -1)).first()
        if room is None or hostel is None:
            v.error("Please select a valid hostel and room.")
        elif room.Hostel_ID_id != hostel.pk:
            v.error("The selected room does not belong to the selected hostel.")
        elif warden_edit and not can_access_hostel(request.user, hostel.Hostel_ID):
            v.error("Wardens can only allocate rooms inside their assigned residence.")

        profile_picture = request.FILES.get('profile_picture')
        if profile_picture and not (getattr(profile_picture, 'content_type', '') or '').startswith('image/'):
            v.error("Profile picture must be an image file.")

        if not v.ok:
            v.flash(request)
            return redirect('edit_student', student_id=student_id)

        student.F_Name = first_name
        student.L_Name = last_name
        student.Contact_Info = contact_info
        student.Address = address
        student.Department = department
        student.FatherName = father_name
        student.Registration_Number = new_registration_number
        if fee_status:
            student.fee_status = fee_status
        if profile_picture:
            student.profile_picture = profile_picture
        try:
            with transaction.atomic():
                if student.user:
                    student.user.email = email
                    if student.user.username == (student.user.email or '') or '@' in (student.user.username or ''):
                        if not User.objects.filter(username__iexact=email).exclude(pk=student.user.pk).exists():
                            student.user.username = email
                    student.user.first_name = first_name
                    student.user.last_name = last_name
                    student.user.save()
                student.save()
                room_changed = allocate_student(student, room)
        except AllocationError as exc:
            messages.error(request, str(exc))
            return redirect('edit_student', student_id=student_id)

        if room_changed:
            log_action(request, 'room_allocated', target_user=student.user,
                       details=f"{student.Registration_Number} -> room {room.Room_No}")
            notify.notify_room_allocation(student, actor=request.user, previous_room=previous_room)

        messages.success(request, 'Student updated successfully!')
        return redirect('list_students')

    # Render the edit student form with current student data
    hostels = scope_queryset(request.user, Hostel.objects.all(), 'Hostel_ID')
    rooms = scope_queryset(request.user, Room.objects.all(), 'Hostel_ID').order_by('Room_No')
    room_data = [{
        'pk': r.pk, 'number': str(r.Room_No), 'type': r.Room_Type or '',
        'hostel_id': r.Hostel_ID_id,
        'available': max(0, int(r.Capacity or 0) - int(r.Students_Alloted or 0)),
    } for r in rooms]

    return render(request, 'student_management/edit_student.html', {
        'student': student, 'hostels': hostels.order_by('Hostel_Name'), 'rooms': rooms,
        'room_data': room_data, 'warden_edit': warden_edit,
    })

def delete_student(request, student_id):
    # Get the student object or return 404 if not found
    student = get_object_or_404(Student, pk=student_id)
    room = student.Room_ID  # Get the assigned room

    if request.method == "POST":
        from .allocation import release_student
        with transaction.atomic():
            release_student(student)
            user = student.user
            log_action(request, 'student_deleted', target_user=user,
                       details=f"{student.Registration_Number} removed")
            portal.student_removed(student, actor=request.user)
            student.delete()

        # Display success message and redirect to the student list
        messages.success(request, "Student deleted successfully, and room availability updated!")
        return redirect("list_students")  # Redirect to student list

    # Render confirmation template
    return render(request, "student_management/delete_student_confirmation.html", {"student": student})

# ===========================
# Add Notice View Function (Admin only)
# List All Notices Function (Admin only)
# View Specific Notice Function (Admin only)
# Edit Notice Function (Admin only)
# Delete Notice Function (Admin only)
# ===========================

@login_required
def add_notice(request):
    # Ensure that only admins can add notices
    if not is_staff_role(request.user):
        return redirect('student_dashboard')  # Redirect non-admin users to their dashboard
    
    # Check if the user has a profile; if not, create one
    if not hasattr(request.user, 'profile'):
        Profile.objects.create(user=request.user, email_verified=True)
    
    # Fetch the admin associated with the logged-in user
    admin = Admin.objects.filter(Email=request.user.email).first() if request.user.email else None
    if admin is None:
        # If the admin doesn't exist, create one (Wardens publishing notices get one too)
        admin = Admin.objects.create(
            Name=request.user.username,
            Admin_Role=role_label(get_user_role(request.user)),
            Email=request.user.email,
            Contact_Information=request.user.profile.contact_info or request.user.email or '-'
        )
    
    # Handle POST request to create a new notice
    if request.method == 'POST':
        from .validation import FormValidator
        v = FormValidator(request.POST)
        title = v.text('title', 'Title', max_length=255, min_length=3)
        content = v.text('content', 'Notice content', min_length=10)
        expiry = v.date('expiry_date', 'Expiry date', required=False, not_before=timezone.localdate())
        if not v.ok:
            v.flash(request)
            return render(request, 'notice_complaint_management/add_notice.html', {'form_data': request.POST})
        expiry_date = None
        if expiry:
            # A notice stays visible until the end of its expiry day.
            expiry_date = timezone.make_aware(datetime.combine(expiry, datetime.max.time().replace(microsecond=0)))

        notice = NoticeBoard.objects.create(
            Title=title,
            Content=content,
            Expiry_Date=expiry_date,
            Admin_ID=admin,  # Automatically link the notice to the admin
            Is_Active=True
        )
        log_action(request, 'notice_published', details=title[:120])
        portal.notice_published(notice, actor=request.user)
        messages.success(request, 'Notice published successfully!')
        return redirect('list_of_notices')

    # Render the notice creation page
    return render(request, 'notice_complaint_management/add_notice.html')

@login_required
def list_of_notices(request):
    # Ensure only admins can access the list of notices
    if not is_staff_role(request.user):
        return redirect('student_notices')  # Redirect students to their notice page
        
    # Fetch all notices from the database, ordered by the most recent
    notices = NoticeBoard.objects.all().order_by('-Created_At')
    
    # Render the list of notices
    return render(request, 'notice_complaint_management/list_of_noticeboard.html', {'notices': notices})

@login_required
def view_notice(request, notice_id):
    # Ensure only admins can view the notice (students are redirected to their version)
    if not is_staff_role(request.user):
        return redirect('student_view_notice', notice_id=notice_id)
        
    try:
        # Fetch the notice using the ID
        notice = NoticeBoard.objects.get(Notice_ID=notice_id)
        return render(request, 'notice_complaint_management/view_notice.html', {'notice': notice})
    except NoticeBoard.DoesNotExist:
        # Handle the case where the notice doesn't exist
        messages.error(request, 'Notice not found!')
        return redirect('list_of_notices')

@login_required
def edit_notice(request, notice_id):
    # Ensure only admins can edit the notice
    if not is_staff_role(request.user):
        return redirect('student_dashboard')  # Redirect non-admin users to their dashboard
    
    try:
        # Fetch the notice to be edited
        notice = NoticeBoard.objects.get(Notice_ID=notice_id)
        
        if request.method == 'POST':
            from .validation import FormValidator
            v = FormValidator(request.POST)
            title = v.text('title', 'Title', max_length=255, min_length=3)
            content = v.text('content', 'Notice content', min_length=10)
            expiry = v.date('expiry_date', 'Expiry date', required=False)
            if not v.ok:
                v.flash(request)
                return render(request, 'notice_complaint_management/edit_notice.html', {'notice': notice})
            notice.Title = title
            notice.Content = content
            notice.Expiry_Date = (timezone.make_aware(datetime.combine(expiry, datetime.max.time().replace(microsecond=0)))
                                  if expiry else None)
            notice.Is_Active = 'is_active' in request.POST
            notice.save()

            messages.success(request, 'Notice updated successfully!')
            return redirect('view_notice', notice_id=notice_id)

        # Render the edit form with current notice data
        return render(request, 'notice_complaint_management/edit_notice.html', {'notice': notice})
    except NoticeBoard.DoesNotExist:
        # Handle case where the notice does not exist
        messages.error(request, 'Notice not found!')
        return redirect('list_of_notices')

@login_required
def delete_notice(request, notice_id):
    # Ensure only admins can delete the notice
    if not is_staff_role(request.user):
        return redirect('student_dashboard')  # Redirect non-admin users to their dashboard

    try:
        # Fetch the notice to be deleted
        notice = NoticeBoard.objects.get(Notice_ID=notice_id)
    except NoticeBoard.DoesNotExist:
        # Handle case where the notice does not exist
        messages.error(request, 'Notice not found!')
        return redirect('list_of_notices')

    # Handle GET request to show the delete confirmation page
    if request.method == 'GET':
        return render(request, 'notice_complaint_management/delete_notice_confirmation.html', {'notice': notice})

    # Handle POST request to delete the notice
    if request.method == 'POST':
        notice.delete()
        messages.success(request, 'Notice deleted successfully!')
        return redirect('list_of_notices')

# ===========================
# Student Notice Views
#Student view All Notices
# ===========================

def live_notices():
    """Published notices students can see: active and not past their expiry date."""
    return NoticeBoard.objects.filter(Is_Active=True).filter(
        Q(Expiry_Date__isnull=True) | Q(Expiry_Date__gte=timezone.now()))


@login_required
def student_notices(request):
    # Fetch all active notices from the database
    notices = live_notices().order_by('-Created_At')

    # Render the notice board for students
    return render(request, 'notice_complaint_management/student_notices.html', {'notices': notices})

@login_required
def student_view_notice(request, notice_id):
    try:
        # Attempt to retrieve the notice by its ID and ensure it is active
        notice = get_object_or_404(live_notices(), Notice_ID=notice_id)
        
        # Render the notice details for the student
        return render(request, 'notice_complaint_management/view_notice_student.html', {'notice': notice})
    
    except NoticeBoard.DoesNotExist:
        # If the notice doesn't exist or isn't active, show an error and redirect
        messages.error(request, 'Notice not found or has been deactivated.')
        return redirect('student_notices')


# ===========================
# Submit Complaint View
# View Complaint Details
# List Complaints View
# ===========================

@login_required
def submit_complaint(request):
    # Ensure the user is a student
    if not hasattr(request.user, 'student'):
        messages.error(request, "You must be a student to submit a complaint.")
        return redirect('student_dashboard')  # Redirect to student dashboard
    
    student = request.user.student  # Get the student object related to the user

    if request.method == "POST":
        from .validation import FormValidator
        v = FormValidator(request.POST)
        complaint_type = v.choice('complaint_type', 'Complaint type',
                                  ['Academic', 'Administrative', 'Facility', 'Technical', 'Other',
                                   'Maintenance', 'Mess', 'Room', 'Security', 'Cleanliness'])
        complaint_description = v.text('complaint_description', 'Description', min_length=10, max_length=2000)
        if not v.ok:
            v.flash(request)
            return render(request, 'notice_complaint_management/submit_complaint.html', {'form_data': request.POST})

        # Fetch the first admin (in a real app, choose an appropriate admin)
        admin = Admin.objects.first()
        if admin is None:
            messages.error(request, "Complaints can't be filed yet because no administrator account exists. Please contact the hostel office.")
            return redirect('student_dashboard')

        # Create and save the complaint
        complaint = Complaint.objects.create(
            Student_ID=student,
            Admin_ID=admin,
            Complaint_Description=complaint_description,
            Complaint_Type=complaint_type,
        )
        notify.notify_complaint(complaint)

        # Notify the student about successful complaint submission
        messages.success(request, "Your complaint has been submitted successfully.")
        return redirect('student_dashboard')  # Redirect to student dashboard

    # Render the complaint submission form
    return render(request, 'notice_complaint_management/submit_complaint.html')

@login_required
def view_complaint(request, complaint_id):
    # Fetch the specific complaint by its ID
    complaint = get_object_or_404(Complaint, Complaint_ID=complaint_id)
    if not can_access_student(request.user, complaint.Student_ID):
        return forbidden(request, message="This complaint belongs to a residence you are not assigned to.")
    if not complaint.is_read and is_staff_role(request.user):
        complaint.is_read = True
        complaint.save(update_fields=['is_read'])
        portal.complaint_reviewed(complaint, actor=request.user)

    # Render the complaint details page
    return render(request, 'notice_complaint_management/view_complaint.html', {'complaint': complaint})

@login_required
def list_complaints(request):
    # Fetch all complaints ordered by creation date (latest first)
    complaints = scope_queryset(request.user, Complaint.objects.all(), 'Student_ID__Hostel_ID').order_by('-Created_At')
    warn_no_hostels(request)

    # Mark the complaints this user can see as read, and tell each student theirs was reviewed
    newly_read = list(complaints.filter(is_read=False).select_related('Student_ID__user'))
    complaints.filter(is_read=False).update(is_read=True)
    for complaint in newly_read:
        portal.complaint_reviewed(complaint, actor=request.user)
    
    # Reset the unread complaints count in the session
    request.session['unread_complaints'] = 0

    # Render the list of complaints
    return render(request, 'notice_complaint_management/list_complaints.html', {'complaints': complaints})


# ===========================
# Visitor Management
# Request Visitor Function
# Update Visitor Request Function
#Visitor Requests
# Admin manages visitor requests
#Student Visistors Request History
# ===========================

@login_required
def request_visitor(request):
    if request.method == 'POST':
        from .validation import FormValidator
        v = FormValidator(request.POST)
        visitor_name = v.text('visitor_name', 'Visitor name', min_length=3, max_length=255)
        contact_info = v.phone('contact_info', 'Visitor contact number')
        visitor_id_proof = v.cnic('cnic', 'Visitor CNIC')
        purpose_of_visit = v.text('purpose_of_visit', 'Purpose of visit', min_length=3, max_length=255)
        time_in = time_out = None
        for field, label in (('time_in', 'Time in'), ('time_out', 'Time out')):
            raw = (request.POST.get(field) or '').strip()
            value = None
            for fmt in ('%Y-%m-%dT%H:%M', '%Y-%m-%dT%H:%M:%S', '%Y-%m-%d %H:%M'):
                try:
                    value = timezone.make_aware(datetime.strptime(raw, fmt))
                    break
                except ValueError:
                    continue
            if value is None:
                v.error(f"{label} is required and must be a valid date and time.")
            if field == 'time_in':
                time_in = value
            else:
                time_out = value
        if time_in and time_out:
            if time_out <= time_in:
                v.error("Time out must be after time in.")
            if time_in < timezone.now() - timedelta(minutes=5):
                v.error("Time in cannot be in the past.")
        if not v.ok:
            v.flash(request)
            return render(request, 'visitor_management/request_visitor.html', {'form_data': request.POST})

        # Ensure that the visitor is linked to the logged-in student
        visitor = Visitor.objects.create(
            name=visitor_name,
            contact_info=contact_info,
            Visitor_ID_Proof=visitor_id_proof,
            purpose_of_visit=purpose_of_visit,
            student=request.user.student  # Link the visitor to the logged-in student
        )

        # Create the visitor request
        visitor_request = VisitorRequest.objects.create(
            student=request.user.student,
            visitor=visitor,
            time_in=time_in,
            time_out=time_out,
            status="PENDING"  # Default status is Pending
        )
        notify.notify_visitor_request(visitor_request)

        messages.success(request, "Visitor request submitted successfully.")
        return redirect('std_request_history')

    return render(request, 'visitor_management/request_visitor.html')

def update_visitor_request(request, id):
    visitor_request = get_object_or_404(VisitorRequest, id=id)
    if not can_access_student(request.user, visitor_request.student):
        return forbidden(request, message="This visitor request belongs to a residence you are not assigned to.")

    if request.method == 'POST':
        status = request.POST.get('status')

        if status not in ['PENDING', 'APPROVED', 'REJECTED']:
            messages.error(request, "Invalid status selected.")
            return redirect('admin_manage_visitor_requests')

        changed = visitor_request.status != status
        visitor_request.status = status
        visitor_request.save()
        if changed:
            notify.notify_visitor_decision(visitor_request)

        messages.success(request, "Visitor request updated successfully.")
        return redirect('admin_manage_visitor_requests')

    return render(request, 'visitor_management/update_visitor_request.html', {'visitor_request': visitor_request})

# Admin manages visitor requests
@login_required
def admin_manage_visitor_requests(request):
    if not is_staff_role(request.user):
        return forbidden(request, roles.STAFF_ROLES)

    # Wardens only see requests from students in their residences
    visitor_requests = scope_queryset(request.user, VisitorRequest.objects.all(), 'student__Hostel_ID')
    warn_no_hostels(request)

    if request.method == 'POST':
        request_id = request.POST.get('request_id')
        status = request.POST.get('status')

        try:
            visitor_request = visitor_requests.get(id=request_id)
            if status not in ['PENDING', 'APPROVED', 'REJECTED']:
                messages.error(request, "Invalid status selected.")
            else:
                changed = visitor_request.status != status
                visitor_request.status = status
                visitor_request.save()
                if changed:
                    notify.notify_visitor_decision(visitor_request)
                messages.success(request, "Visitor request updated successfully.")
        except VisitorRequest.DoesNotExist:
            messages.error(request, "Visitor request not found.")
    
    # Only mark them as read AFTER processing the request
    visitor_requests.filter(is_read=False).update(is_read=True)

    return render(request, 'visitor_management/admin_manage_visitor_requests.html', {'visitor_requests': visitor_requests})
  
@login_required
def visitor_requests(request):
    # Get all visitor requests for the logged-in student
    visitor_requests = VisitorRequest.objects.filter(student=request.user.student)
    return render(request, 'visitor_management/visitor_requests.html', {'visitor_requests': visitor_requests})

@login_required
def std_request_history(request):
    # Fetch all visitor requests for the logged-in student
    student = request.user.student
    requests = VisitorRequest.objects.filter(student=student)
    return render(request, 'visitor_management/all_std_request_history.html', {'requests': requests})


# ===========================
# Disciplinary Management
# Admin Shocase Notices
# Create ShoseCase Notices 
# Edith ShoCase Notices Function
# Delete ShoCase Notices Function
# Student ShoCase Notices Function
# Views Student  ShoCase Notices Function
# ===========================


# Add these functions to your hostel/views.py file
# Helper function to count unread notices - add this to your existing context processors
def unread_notices_count(request):
    if request.user.is_authenticated:
        if hasattr(request.user, 'student'):
            student_unread_showcase_notices = StudentShowcaseNotice.objects.filter(
                student=request.user.student,
                read=False
            ).count()
            return {'student_unread_showcase_notices': student_unread_showcase_notices}
        elif is_staff_role(request.user):
            unread_showcase_notices = ShowcaseNotice.objects.filter(
                studentshowcasenotice__read=False
            ).distinct().count()
            return {'unread_showcase_notices': unread_showcase_notices}
    return {}

# Admin Views for Showcase Notices
@login_required
@user_passes_test(is_staff_role)
def admin_showcase_notices(request):
    notices = ShowcaseNotice.objects.all().order_by('-created_date')
    if is_warden(request.user):
        notices = notices.filter(students__Hostel_ID__in=warden_hostel_ids(request.user)).distinct()
    notices = notices.annotate(
        student_total=Count('studentshowcasenotice', distinct=True),
        unread_total=Count('studentshowcasenotice', filter=Q(studentshowcasenotice__read=False), distinct=True),
        unpaid_total=Count('studentshowcasenotice', filter=Q(studentshowcasenotice__paid=False), distinct=True),
    ).prefetch_related('studentshowcasenotice_set__student')

    context = {
        'notices': notices,
    }
    return render(request, 'student_showcaseNotice/admin_showcase_notices.html', context)

@login_required
@user_passes_test(is_staff_role)
def create_showcase_notice(request):
    if request.method == 'POST':
        form = _scoped_notice_form(request, ShowcaseNoticeForm(request.POST))
        if form.is_valid():
            notice = form.save(commit=False)
            notice.created_by = request.user
            notice.save()
            
            # Add selected students to the notice
            selected_students = list(form.cleaned_data['students'])
            if is_warden(request.user):
                outside = [st for st in selected_students if not can_access_student(request.user, st)]
                if outside:
                    notice.delete()
                    messages.error(request, "You can only issue notices to students in your assigned residence.")
                    return render(request, 'student_showcaseNotice/create_showcase_notice.html', {'form': form})
            for student in selected_students:
                StudentShowcaseNotice.objects.create(student=student, notice=notice)
            notify.notify_disciplinary_notice(notice, selected_students)
            portal.disciplinary_notice(notice, selected_students, actor=request.user)
            log_action(request, 'disciplinary_notice', details=f"notice {notice.pk} to {len(selected_students)} student(s)")
            
            messages.success(request, 'Disciplinary notice created successfully.')
            return redirect('admin_showcase_notices')  # Use the URL name, not the path
        messages.error(request, 'Please fix the highlighted fields.')
    else:
        form = _scoped_notice_form(request, ShowcaseNoticeForm())

    context = {
        'form': form,
    }
    return render(request, 'student_showcaseNotice/create_showcase_notice.html', context)


def _scoped_notice_form(request, form):
    """Wardens may only pick students from their assigned residences."""
    form.fields['students'].queryset = scope_queryset(request.user, form.fields['students'].queryset, 'Hostel_ID')
    return form

@login_required
@user_passes_test(is_staff_role)
def view_showcase_notice(request, notice_id):
    notice = get_object_or_404(ShowcaseNotice, id=notice_id)
    student_notices = StudentShowcaseNotice.objects.filter(notice=notice)
    
    context = {
        'notice': notice,
        'student_notices': student_notices,
    }
    return render(request, 'student_showcaseNotice/view_showcase_notice.html', context)

@login_required
@user_passes_test(is_staff_role)
def edit_showcase_notice(request, notice_id):
    # Fetch the notice using its ID
    notice = get_object_or_404(ShowcaseNotice, id=notice_id)
    
    if request.method == 'POST':
        # Create the form instance with POST data
        form = _scoped_notice_form(request, ShowcaseNoticeForm(request.POST, instance=notice))
        if form.is_valid():
            # Save the notice
            notice = form.save()
            
            # Get the list of students currently associated with the notice
            # Get the list of students currently associated with the notice
            current_students = set(StudentShowcaseNotice.objects.filter(notice=notice).values_list('student_id', flat=True))

            # Get the list of students selected in the form
            selected_students = set(student.pk for student in form.cleaned_data['students'])

            # Add new students
            for student in form.cleaned_data['students']:
                if student.pk not in current_students:
                    StudentShowcaseNotice.objects.create(student=student, notice=notice)
            # Remove students that were unselected
            StudentShowcaseNotice.objects.filter(notice=notice).exclude(student__in=form.cleaned_data['students']).delete()
            
            messages.success(request, 'Disciplinary notice updated successfully.')
            return redirect('admin_showcase_notices')  # Redirect to the notices list
        messages.error(request, 'Please fix the highlighted fields.')
    else:
        form = _scoped_notice_form(request, ShowcaseNoticeForm(instance=notice))
        form.initial['students'] = notice.students.all()  # Pre-populate the students field
    
    context = {
        'form': form,
        'notice': notice,
    }
    return render(request, 'student_showcaseNotice/edit_showcase_notice.html', context)


@login_required
@user_passes_test(is_staff_role)
def delete_showcase_notice(request, notice_id):
    notice = get_object_or_404(ShowcaseNotice, id=notice_id)
    
    if request.method == 'POST':
        notice.delete()
        messages.success(request, 'Disciplinary notice deleted successfully.')
        return redirect('admin_showcase_notices')
    
    context = {
        'notice': notice,
    }
    return render(request, 'student_showcaseNotice/delete_showcase_notice.html', context)

def mark_showcase_fine_paid(request, student_notice_id):
    """Staff mark one student's disciplinary fine as paid (POST only)."""
    student_notice = get_object_or_404(StudentShowcaseNotice.objects.select_related('student', 'notice'), pk=student_notice_id)
    if request.method != 'POST':
        return redirect('view_showcase_notice', notice_id=student_notice.notice_id)
    if not can_access_student(request.user, student_notice.student):
        return forbidden(request, message="This student is not in a residence assigned to you.")
    if not student_notice.notice.fine_amount:
        messages.warning(request, "This notice has no fine to pay.")
    elif student_notice.paid:
        messages.info(request, "This fine is already marked as paid.")
    else:
        student_notice.mark_as_paid()
        log_action(request, 'fine_paid', target_user=student_notice.student.user,
                   details=f"notice {student_notice.notice_id}: Rs {student_notice.notice.fine_amount}")
        messages.success(request, f"Fine marked as paid for {student_notice.student.F_Name} {student_notice.student.L_Name}.")
    return redirect('view_showcase_notice', notice_id=student_notice.notice_id)


# Student Views for Showcase Notices
@login_required
def student_showcase_notices(request):
    student = request.user.student
    student_notices = StudentShowcaseNotice.objects.filter(student=student).order_by('-notice__created_date')
    
    context = {
        'student_notices': student_notices,
    }
    return render(request, 'student_showcaseNotice/student_showcase_notices.html', context)

@login_required
def view_student_showcase_notice(request, notice_id):
    student = request.user.student
    student_notice = get_object_or_404(StudentShowcaseNotice, notice_id=notice_id, student=student)
    
    # Mark notice as read if not already
    if not student_notice.read:
        student_notice.mark_as_read()
    
    context = {
        'student_notice': student_notice,
    }
    return render(request, 'student_showcaseNotice/view_student_showcase_notice.html', context)

# ===========================
# Mess Management System
# View Mess Membership Status
# Mess Membership and Attendance Management
# Apply For Mess Membership
# Mess Request
# Admin Mess Management System Active Memeber , Reject Application, Pending Application
# ===========================

from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from .roles import staff_member_required  # role-aware: Owner, University Admin, Warden
from django.contrib import messages
from django.utils import timezone
from datetime import datetime, date
from base64 import b64decode
import base64

from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from .roles import staff_member_required  # role-aware: Owner, University Admin, Warden
from django.contrib import messages
from django.utils import timezone
from datetime import datetime, date
from base64 import b64decode
import base64

@login_required
def mess_status(request):
    try:
        mess_membership = MessMembership.objects.get(student=request.user.student)
        
        if mess_membership.approved and mess_membership.is_active:
            status_message = "Your application has been approved and is active!"
            status_class = "success"
        elif mess_membership.approved and not mess_membership.is_active:
            status_message = "Your application has been approved but is currently inactive. You can apply again to reactivate."
            status_class = "warning"
        elif mess_membership.status == "Rejected":
            status_message = "Your application has been rejected. You can apply again."
            status_class = "danger"
        else:
            status_message = "Your application is still pending. Please wait for admin approval."
            status_class = "warning"

        return render(request, 'mess_management/mess_status.html', {
            'status_message': status_message,
            'status_class': status_class,
            'mess_membership': mess_membership,
        })

    except MessMembership.DoesNotExist:
        messages.warning(request, "You have not applied for mess yet. Please apply first.")
        return redirect('apply_for_mess')

from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.utils.decorators import method_decorator
from django.views.decorators.http import require_http_methods
from datetime import datetime, date
from django.utils import timezone
from django.db.models import Q
import base64
import json
import requests
from .models import MessMembership, Fingerprint

# Flask service URL
FLASK_SERVICE_URL = "http://127.0.0.1:5000"

@login_required
def apply_for_mess(request):
    # Check for existing ACTIVE membership only
    try:
        existing_active_membership = MessMembership.objects.filter(
            student=request.user.student, 
            approved=True, 
            is_active=True
        ).first()

        if existing_active_membership:
            messages.info(request, "You already have an active mess membership.")
            return redirect('mess_status')
    except Exception:
        pass

    # Check for fingerprint enrollment
    try:
        fingerprint = Fingerprint.objects.get(student=request.user.student)
        fingerprint_enrolled = True
    except Fingerprint.DoesNotExist:
        fingerprint_enrolled = False

    # Only check for PENDING applications (allow reapplication if rejected or inactive)
    try:
        pending_membership = MessMembership.objects.get(
            student=request.user.student, 
            approved=False, 
            status="Pending"
        )
        messages.info(request, "You have already applied for mess membership. Please wait for admin approval.")
        return redirect('mess_status')
    except MessMembership.DoesNotExist:
        pass

    if request.method == 'POST':
        start_date = request.POST.get('start_date')
        end_date = request.POST.get('end_date')
        department = request.POST.get('department')
        fingerprint_data = request.POST.get('fingerprint_data')

        # Validate dates
        try:
            start_date = datetime.strptime(start_date, '%Y-%m-%d').date()
            end_date = datetime.strptime(end_date, '%Y-%m-%d').date()

            if start_date >= end_date:
                messages.error(request, "End date must be after start date.")
                return render(request, 'mess_management/mess_apply.html', {
                    'fingerprint_enrolled': fingerprint_enrolled
                })

            if start_date < date.today():
                messages.error(request, "Start date cannot be in the past.")
                return render(request, 'mess_management/mess_apply.html', {
                    'fingerprint_enrolled': fingerprint_enrolled
                })
        except ValueError:
            messages.error(request, "Invalid date format.")
            return render(request, 'mess_management/mess_apply.html', {
                'fingerprint_enrolled': fingerprint_enrolled
            })

        if fingerprint_data:
            try:
                # Convert fingerprint data to binary format
                if isinstance(fingerprint_data, str):
                    try:
                        fingerprint_bytes = base64.b64decode(fingerprint_data)
                    except:
                        fingerprint_bytes = fingerprint_data.encode('utf-8')
                else:
                    fingerprint_bytes = fingerprint_data

                # Create or update fingerprint record
                fingerprint, created = Fingerprint.objects.update_or_create(
                    student=request.user.student,
                    defaults={'fingerprint_template': fingerprint_bytes}
                )

                # Check if there's an existing rejected OR inactive membership to update
                try:
                    existing_membership = MessMembership.objects.filter(
                        student=request.user.student
                    ).filter(
                        Q(status="Rejected") | Q(approved=True, is_active=False)
                    ).first()
                    
                    if existing_membership:
                        # Update the existing rejected/inactive application
                        existing_membership.start_date = start_date
                        existing_membership.end_date = end_date
                        existing_membership.department = department
                        existing_membership.is_active = False
                        existing_membership.approved = False
                        existing_membership.status = "Pending"
                        existing_membership.date_applied = timezone.now()
                        existing_membership.fingerprint = fingerprint
                        existing_membership.save()
                        
                        messages.success(request, "Your mess membership application has been resubmitted successfully. Please wait for approval.")
                    else:
                        # Create new membership application
                        membership = MessMembership(
                            student=request.user.student,
                            start_date=start_date,
                            end_date=end_date,
                            department=department,
                            is_active=False,
                            approved=False,
                            status="Pending",
                            fingerprint=fingerprint
                        )
                        membership.save()
                        
                        messages.success(request, "Mess membership application with fingerprint submitted successfully. Please wait for approval.")

                except Exception as e:
                    # If there's any issue with updating, create new application
                    membership = MessMembership(
                        student=request.user.student,
                        start_date=start_date,
                        end_date=end_date,
                        department=department,
                        is_active=False,
                        approved=False,
                        status="Pending",
                        fingerprint=fingerprint
                    )
                    membership.save()
                    
                    messages.success(request, "Mess membership application with fingerprint submitted successfully. Please wait for approval.")

                notify.notify_mess_application(request.user.student)
                return redirect('mess_status')
                
            except Exception as e:
                messages.error(request, f"Error submitting application: {str(e)}")
                return render(request, 'mess_management/mess_apply.html', {
                    'fingerprint_enrolled': fingerprint_enrolled
                })
        else:
            messages.error(request, "Fingerprint scan is required for mess application. Please scan your fingerprint.")
            return render(request, 'mess_management/mess_apply.html', {
                'fingerprint_enrolled': fingerprint_enrolled
            })

    # Handle GET request - render the form
    return render(request, 'mess_management/mess_apply.html', {
        'fingerprint_enrolled': fingerprint_enrolled
    })


def _fingerprint_mock_enabled():
    return getattr(settings, 'FINGERPRINT_MOCK', True)


@login_required
@require_http_methods(["GET"])
def check_flask_service_status(request):
    """Is the local fingerprint (Flask) service running? Reports mock mode when it is not."""
    try:
        response = requests.get(f"{FLASK_SERVICE_URL}/status", timeout=2)
        if response.status_code == 200:
            data = response.json()
            return JsonResponse({
                'success': True,
                'mock': False,
                'status': data.get('status', 'unknown'),
                'message': data.get('message', 'Service is running'),
                'sdk_available': data.get('sdk_available', False)
            })
    except (requests.exceptions.RequestException, ValueError):
        pass
    if _fingerprint_mock_enabled():
        return JsonResponse({'success': True, 'mock': True,
                             'message': 'Scanner not connected - demo (mock) fingerprint mode is on.'})
    return JsonResponse({'success': False, 'mock': False,
                         'message': 'Fingerprint service is not running. Please start the fingerprint service.'})


@login_required
@require_http_methods(["POST"])
def capture_fingerprint_api(request):
    """Capture a fingerprint through the local Flask service.

    When the scanner service is not running and FINGERPRINT_MOCK is on (the default for
    this project), a demo template unique to the student is returned instead so the mess
    application flow can be completed without hardware."""
    try:
        response = requests.get(f"{FLASK_SERVICE_URL}/capture", timeout=40)
        if response.status_code == 200:
            return JsonResponse(response.json())
        service_error = 'Failed to communicate with fingerprint service'
    except requests.exceptions.Timeout:
        return JsonResponse({'success': False, 'message': 'Fingerprint capture timed out. Please try again.'})
    except (requests.exceptions.RequestException, ValueError) as exc:
        service_error = f'Fingerprint service is not reachable ({exc.__class__.__name__}).'

    if _fingerprint_mock_enabled():
        import hashlib
        student = getattr(request.user, 'student', None)
        seed = f"uniadmin-mock-{student.pk if student else request.user.pk}".encode()
        template = base64.b64encode(hashlib.sha256(seed).digest() * 4).decode()
        return JsonResponse({'success': True, 'mock': True, 'template': template,
                             'message': 'Demo fingerprint captured (scanner not connected).'})
    return JsonResponse({'success': False, 'message': service_error})


@login_required
@require_http_methods(["GET"])
def check_fingerprint_enrollment(request):
    student = getattr(request.user, 'student', None)
    enrolled = bool(student) and Fingerprint.objects.filter(student=student).exists()
    return JsonResponse({'enrolled': enrolled})

@login_required
@csrf_exempt
@require_http_methods(["POST"])
def verify_fingerprint_api(request):
    """API endpoint to verify fingerprint"""
    try:
        # Get the stored fingerprint template for the user
        try:
            fingerprint_record = Fingerprint.objects.get(student=request.user.student)
            stored_template = base64.b64encode(fingerprint_record.fingerprint_template).decode('utf-8')
        except Fingerprint.DoesNotExist:
            return JsonResponse({
                'success': False,
                'message': 'No stored fingerprint found for verification'
            })

        # Get captured template from request
        data = json.loads(request.body)
        captured_template = data.get('captured_template')
        
        if not captured_template:
            return JsonResponse({
                'success': False,
                'message': 'No captured fingerprint template provided'
            })

        # Send verification request to Flask service
        verification_data = {
            'stored_template': stored_template,
            'captured_template': captured_template
        }
        
        response = requests.post(
            f"{FLASK_SERVICE_URL}/verify", 
            json=verification_data,
            timeout=10
        )
        
        if response.status_code == 200:
            return JsonResponse(response.json())
        else:
            return JsonResponse({
                'success': False,
                'message': 'Failed to verify fingerprint'
            })
            
    except Exception as e:
        return JsonResponse({
            'success': False,
            'message': f'Verification error: {str(e)}'
        })

@login_required
def enroll_fingerprint(request):
    """Standalone fingerprint enrollment page"""
    try:
        fingerprint = Fingerprint.objects.get(student=request.user.student)
        fingerprint_enrolled = True
    except Fingerprint.DoesNotExist:
        fingerprint_enrolled = False

    if request.method == 'POST':
        fingerprint_data = request.POST.get('fingerprint_data')
        
        if fingerprint_data:
            try:
                # Convert fingerprint data to binary format
                if isinstance(fingerprint_data, str):
                    try:
                        fingerprint_bytes = base64.b64decode(fingerprint_data)
                    except:
                        fingerprint_bytes = fingerprint_data.encode('utf-8')
                else:
                    fingerprint_bytes = fingerprint_data

                # Create or update fingerprint record
                fingerprint, created = Fingerprint.objects.update_or_create(
                    student=request.user.student,
                    defaults={'fingerprint_template': fingerprint_bytes}
                )

                if created:
                    messages.success(request, "Fingerprint enrolled successfully!")
                else:
                    messages.success(request, "Fingerprint updated successfully!")
                
                return redirect('mess_status')  # or wherever you want to redirect
                
            except Exception as e:
                messages.error(request, f"Error enrolling fingerprint: {str(e)}")
        else:
            messages.error(request, "Fingerprint data is required.")

    return render(request, 'mess_management/enroll_fingerprint.html', {
        'fingerprint_enrolled': fingerprint_enrolled
    })

# Add these URL patterns to your urls.py:
"""
# In your urls.py, add these patterns:

from django.urls import path
from . import views

urlpatterns = [
    # ... your existing patterns ...
    path('check-service-status/', views.check_flask_service_status, name='check_flask_service_status'),
    path('api/capture-fingerprint/', views.capture_fingerprint_api, name='capture_fingerprint_api'),
    path('api/verify-fingerprint/', views.verify_fingerprint_api, name='verify_fingerprint_api'),
    path('enroll-fingerprint/', views.enroll_fingerprint, name='enroll_fingerprint'),
]
"""
# Admin views remain the same but with improved error handling
@staff_member_required
def admin_mess_management(request):
    # Fetch different categories of memberships
    memberships = scope_queryset(request.user, MessMembership.objects.all(), 'student__Hostel_ID')
    warn_no_hostels(request)
    active_memberships = memberships.filter(approved=True, is_active=True).order_by('-date_applied')
    inactive_memberships = memberships.filter(approved=True, is_active=False).order_by('-date_applied')
    rejected_memberships = memberships.filter(status="Rejected").order_by('-date_applied')
    pending_requests = memberships.filter(approved=False, status="Pending").order_by('-date_applied')
    
    # Handle activation/deactivation of memberships
    if request.method == 'POST':
        request_id = request.POST.get('request_id')
        action = request.POST.get('action')
        
        try:
            mess_request = memberships.get(id=request_id)
            
            if action == 'activate':
                mess_request.is_active = True
                mess_request.save()
                messages.success(request, f"Membership for {mess_request.student} activated successfully!")
                
            elif action == 'deactivate':
                mess_request.is_active = False
                mess_request.save()
                messages.success(request, f"Membership for {mess_request.student} deactivated successfully!")
                
        except MessMembership.DoesNotExist:
            messages.error(request, "Membership not found!")
            
        return redirect('admin_mess_management')
    
    context = {
        'active_memberships': active_memberships,
        'inactive_memberships': inactive_memberships,
        'rejected_memberships': rejected_memberships,
        'pending_requests': pending_requests,
        'active_tab': 'active'
    }
    
    return render(request, 'mess_management/admin_mess_management.html', context)

@staff_member_required
def mess_request(request):
    # Fetch pending requests
    memberships = scope_queryset(request.user, MessMembership.objects.all(), 'student__Hostel_ID')
    warn_no_hostels(request)
    pending_requests = memberships.filter(approved=False, status="Pending").order_by('-date_applied')
    
    if request.method == 'POST':
        request_id = request.POST.get('request_id')
        action = request.POST.get('action')
        
        try:
            mess_request = memberships.get(id=request_id)
            
            if action == 'approve':
                mess_request.approved = True
                mess_request.is_active = True
                mess_request.status = "Approved"
                mess_request.save()
                notify.notify_mess_decision(mess_request, approved=True)
                messages.success(request, f"Membership for {mess_request.student} approved successfully!")
            
            elif action == 'reject':
                mess_request.approved = False
                mess_request.is_active = False
                mess_request.status = "Rejected"
                mess_request.save()
                notify.notify_mess_decision(mess_request, approved=False)
                messages.success(request, f"Membership request for {mess_request.student} rejected successfully!")
            
            elif action == 'deactivate':
                mess_request.is_active = False
                mess_request.save()
                messages.success(request, f"Membership for {mess_request.student} deactivated successfully!")
            
            elif action == 'activate':
                mess_request.is_active = True
                mess_request.save()
                messages.success(request, f"Membership for {mess_request.student} activated successfully!")
        
        except MessMembership.DoesNotExist:
            messages.error(request, "Request not found!")
        
        return redirect('mess_request')
    
    context = {
        'pending_requests': pending_requests,
        'active_tab': 'pending'
    }
    
    return render(request, 'mess_management/mess_request.html', context)

@staff_member_required
def inactive_memberships(request):
    # Fetch inactive mess memberships (students who have mess membership but not active)
    inactive_memberships = scope_queryset(request.user, MessMembership.objects.filter(
        approved=True, 
        is_active=False
    ), 'student__Hostel_ID').order_by('-date_applied')

    # Fetch students who are in a hostel but do not have a mess membership (haven't joined the mess)
    students_not_in_mess = scope_queryset(request.user, Student.objects.all(), 'Hostel_ID').filter(
        Room_ID__isnull=False  # Ensure the student is assigned to a room (i.e., in a hostel)
    ).exclude(
        messmembership__isnull=False  # Ensure they have no mess membership
    )
    
    # Combine both querysets by preparing two different lists for rendering in the context
    context = {
        'inactive_memberships': inactive_memberships,
        'students_not_in_mess': students_not_in_mess,
        'active_tab': 'inactive'  # Mark this tab as active
    }

    # Handle activation of inactive memberships
    if request.method == 'POST':
        request_id = request.POST.get('request_id')
        action = request.POST.get('action')

        try:
            mess_request = MessMembership.objects.get(id=request_id)

            if action == 'activate':
                mess_request.is_active = True
                mess_request.save()
                messages.success(request, f"Membership for {mess_request.student} activated successfully!")

        except MessMembership.DoesNotExist:
            messages.error(request, "Membership not found!")

        return redirect('inactive_memberships')

    return render(request, 'mess_management/inactive_memberships.html', context)

@staff_member_required
def rejected_applications(request):
    # Fetch rejected applications
    rejected_memberships = scope_queryset(request.user, MessMembership.objects.filter(status="Rejected"), 'student__Hostel_ID').order_by('-date_applied')
    
    context = {
        'rejected_memberships': rejected_memberships,
        'active_tab': 'rejected'  # Mark this tab as active
    }
    
    return render(request, 'mess_management/rejected_applications.html', context)

# ===========================
# Mess Attandance Management System
# Admin Manage Attandance 
# Mark Attandance BreakFAst, Lunch, TeaBreak, Dinner Attandance 

# ===========================


from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from .roles import staff_member_required  # role-aware: Owner, University Admin, Warden
from django.contrib import messages
from django.utils import timezone
from django.db.models import Q
from datetime import datetime, timedelta

@staff_member_required
def manage_attendance(request):
    """Mess attendance for staff: one page, a tab per meal, date + student filters.

    GET ?meal=BF|LN|ET|DN (default BF), ?date=YYYY-MM-DD, ?student=<name / reg. no>, ?page=N
    Wardens only see students in their assigned hostels.
    """
    from django.core.paginator import Paginator
    meals = [('BF', 'Breakfast', 'fa-coffee'), ('LN', 'Lunch', 'fa-hamburger'),
             ('ET', 'Tea Break', 'fa-mug-hot'), ('DN', 'Dinner', 'fa-drumstick-bite')]
    meal_codes = [m[0] for m in meals]
    meal_filter = request.GET.get('meal') or 'BF'
    if meal_filter not in meal_codes:
        meal_filter = 'BF'
    date_filter = (request.GET.get('date') or '').strip()
    student_search = (request.GET.get('student') or '').strip()

    base_query = scope_queryset(request.user, MessAttendance.objects.select_related('student'), 'student__Hostel_ID')
    if date_filter:
        try:
            base_query = base_query.filter(date=datetime.strptime(date_filter, '%Y-%m-%d').date())
        except ValueError:
            messages.error(request, "Invalid date. Please pick a date from the calendar.")
            date_filter = ''
    if student_search:
        base_query = base_query.filter(
            Q(student__F_Name__icontains=student_search) |
            Q(student__L_Name__icontains=student_search) |
            Q(student__Registration_Number__icontains=student_search) |
            Q(student__user__username__icontains=student_search)
        )

    counts = {row['meal_time']: row['n'] for row in base_query.values('meal_time').annotate(n=Count('id'))}
    tabs = [{'code': c, 'label': l, 'icon': i, 'count': counts.get(c, 0), 'active': c == meal_filter} for c, l, i in meals]
    records = base_query.filter(meal_time=meal_filter).order_by('-date', 'student__F_Name', '-id')
    present = records.filter(is_present=True).count()
    total = records.count()
    page = Paginator(records, 25).get_page(request.GET.get('page'))

    context = {
        'tabs': tabs,
        'meal_filter': meal_filter,
        'meal_label': dict((c, l) for c, l, _ in meals)[meal_filter],
        'records': page,
        'page_obj': page,
        'date_filter': date_filter,
        'student_search': student_search,
        'stats': {'total': total, 'present': present, 'absent': total - present},
    }
    return render(request, 'mess_management/manage_attendance.html', context)


@login_required
def mark_attendance(request):
    student = request.user.student
    
    # Check if the student is a mess member
    mess_membership = MessMembership.objects.filter(student=student, approved=True, is_active=True).first()
    if not mess_membership:
        messages.error(request, "You are not a mess member. Please apply for a mess membership first.")
        return redirect('apply_for_mess')

    # Proceed with marking attendance if the student is a mess member
    today = timezone.now().date()
    
    # Get all meal times
    meal_times = [
        {'code': 'BF', 'name': 'Breakfast'},
        {'code': 'LN', 'name': 'Lunch'},
        {'code': 'ET', 'name': 'Evening Tea'},
        {'code': 'DN', 'name': 'Dinner'}
    ]
    all_meal_codes = {meal['code'] for meal in meal_times}
    
    # Check which meal times have already been marked today
    marked_meals = set(MessAttendance.objects.filter(
        student=student,
        date=today
    ).values_list('meal_time', flat=True))
    
    # Process form submission
    if request.method == 'POST':
        attendance_marked = False
        for meal_code in all_meal_codes:
            checkbox_name = f'is_present_{meal_code}'
            
            # Only process if this meal hasn't been marked yet
            if meal_code not in marked_meals and checkbox_name in request.POST:
                try:
                    # Get current meal price from menu
                    menu_item = MessMenu.objects.filter(meal_time=meal_code, date=today).first()
                    
                    price = menu_item.price if menu_item else 0
                    
                    # Create attendance record
                    MessAttendance.objects.create(
                        student=student,
                        date=today,
                        meal_time=meal_code,
                        is_present=True,
                        price_charged=price
                    )
                    attendance_marked = True
                    
                except Exception as e:
                    messages.error(request, f"Error marking attendance for {meal_code}: {str(e)}")
        
        if attendance_marked:
            messages.success(request, "Attendance marked successfully!")
        
        return redirect('mess_attendance')
    
    # Calculate remaining meals to be marked
    remaining_meals = all_meal_codes - marked_meals
    
    # Get attendance for the last 30 days
    start_date = today - timezone.timedelta(days=30)
    
    # Get all attendance records in the date range
    attendance_records = MessAttendance.objects.filter(
        student=student,
        date__gte=start_date,
        date__lte=today
    ).order_by('-date')
    
    # Organize attendance by date for display
    attendance_by_date = {}
    
    for record in attendance_records:
        if record.date not in attendance_by_date:
            attendance_by_date[record.date] = {
                'date': record.date,
                'meals': {}
            }
        
        attendance_by_date[record.date]['meals'][record.meal_time] = {
            'is_present': record.is_present,
            'price': record.price_charged
        }
    
    # Convert to list and sort by date
    attendance_history = list(attendance_by_date.values())
    attendance_history.sort(key=lambda x: x['date'], reverse=True)
    
    context = {
        'attendance_history': attendance_history,
        'meal_times': meal_times,
        'marked_meals': marked_meals,
        'remaining_meals': remaining_meals
    }
    
    return render(request, 'mess_management/mess_attendance.html', context)


@login_required
def mess_attendance(request):
    student = request.user.student
    today = timezone.now().date()
    
    # Check if the student is a mess member with an approved and active membership
    try:
        mess_membership = MessMembership.objects.get(
            student=student, 
            approved=True, 
            is_active=True
        )
    except MessMembership.DoesNotExist:
        # Check if student has applied but not approved
        pending_application = MessMembership.objects.filter(student=student).first()
        if pending_application:
            if pending_application.status == "Rejected":
                messages.error(request, "Your mess membership application was rejected. Please contact the administration.")
            else:
                messages.warning(request, "Your mess membership application is still pending approval. You cannot mark attendance until it's approved.")
            return redirect('mess_status')
        else:
            # No application exists
            messages.warning(request, "You are not a mess member. Please apply for mess membership first.")
            return redirect('apply_for_mess')
    
    # Get all meal times
    meal_times = [
        {'code': 'BF', 'name': 'Breakfast'},
        {'code': 'LN', 'name': 'Lunch'},
        {'code': 'ET', 'name': 'Evening Tea'},
        {'code': 'DN', 'name': 'Dinner'}
    ]
    all_meal_codes = {meal['code'] for meal in meal_times}
    
    # Check which meal times have already been marked today
    marked_meals = set(MessAttendance.objects.filter(
        student=student,
        date=today
    ).values_list('meal_time', flat=True))
    
    # Process form submission
    if request.method == 'POST':
        attendance_marked = False
        for meal_code in all_meal_codes:
            checkbox_name = f'is_present_{meal_code}'
            
            # Only process if this meal hasn't been marked yet
            if meal_code not in marked_meals and checkbox_name in request.POST:
                try:
                    # Get current meal price from menu
                    menu_item = MessMenu.objects.filter(meal_time=meal_code, date=today).first()
                    
                    price = menu_item.price if menu_item else 0
                    
                    # Create attendance record
                    MessAttendance.objects.create(
                        student=student,
                        date=today,
                        meal_time=meal_code,
                        is_present=True,
                        price_charged=price
                    )
                    attendance_marked = True
                    
                except Exception as e:
                    messages.error(request, f"Error marking attendance: {str(e)}")
        
        if attendance_marked:
            messages.success(request, "Attendance marked successfully!")
            
        return redirect('mess_attendance')
    
    # Calculate remaining meals to be marked
    remaining_meals = all_meal_codes - marked_meals
    
    # Get search parameters for attendance history
    date_search = request.GET.get('date_search')
    meal_search = request.GET.get('meal_search')
    
    # Get attendance for the last 30 days (or filtered)
    start_date = today - timezone.timedelta(days=30)
    
    # Build query for attendance records
    attendance_query = MessAttendance.objects.filter(
        student=student,
        date__gte=start_date,
        date__lte=today
    )
    
    # Apply search filters
    if date_search:
        try:
            search_date = datetime.strptime(date_search, '%Y-%m-%d').date()
            attendance_query = attendance_query.filter(date=search_date)
        except ValueError:
            messages.error(request, "Invalid date format for search.")
    
    if meal_search:
        attendance_query = attendance_query.filter(meal_time=meal_search)
    
    attendance_records = attendance_query.order_by('-date')
    
    # Organize attendance by date for display
    attendance_by_date = {}
    
    for record in attendance_records:
        if record.date not in attendance_by_date:
            attendance_by_date[record.date] = {
                'date': record.date,
                'meals': {}
            }
        
        attendance_by_date[record.date]['meals'][record.meal_time] = {
            'is_present': record.is_present,
            'price': record.price_charged
        }
    
    # Convert to list and sort by date
    attendance_history = list(attendance_by_date.values())
    attendance_history.sort(key=lambda x: x['date'], reverse=True)
    
    # Meal choices for search dropdown
    meal_choices = [
        ('', 'All Meals'),
        ('BF', 'Breakfast'),
        ('LN', 'Lunch'),
        ('ET', 'Evening Tea'),
        ('DN', 'Dinner')
    ]
    
    context = {
        'attendance_history': attendance_history,
        'meal_times': meal_times,
        'marked_meals': marked_meals,
        'remaining_meals': remaining_meals,
        'mess_membership': mess_membership,
        'date_search': date_search,
        'meal_search': meal_search,
        'meal_choices': meal_choices,
    }
    
    return render(request, 'mess_management/mess_attendance.html', context)


def _meal_attendance_redirect(request, meal_code):
    """Old per-meal URLs now open the single tabbed attendance page on that meal."""
    from urllib.parse import urlencode
    params = {'meal': meal_code}
    if request.GET.get('date'):
        params['date'] = request.GET['date']
    if request.GET.get('student'):
        params['student'] = request.GET['student']
    return redirect(f"{reverse('manage_attendance')}?{urlencode(params)}")


@staff_member_required
def breakfast_attendance(request):
    return _meal_attendance_redirect(request, 'BF')


@staff_member_required
def lunch_attendance(request):
    return _meal_attendance_redirect(request, 'LN')


@staff_member_required
def tea_break_attendance(request):
    return _meal_attendance_redirect(request, 'ET')


@staff_member_required
def dinner_attendance(request):
    return _meal_attendance_redirect(request, 'DN')


# ===========================
# Mess Menu Management (Admin)
# Add Mess Menu Function
# Add Multiple Mess Menu
# View Mess Menu
# ===========================

@staff_member_required
def add_mess_menu(request):
    if request.method == 'POST':
        from .validation import FormValidator
        v = FormValidator(request.POST)
        date_obj = v.date('date', 'Date')
        meal_time = v.choice('meal_time', 'Meal', MessMenu.MEAL_CHOICES)
        dish_name = v.text('dish_name', 'Dish name', min_length=2, max_length=500)
        price = v.decimal('price', 'Price', min_value=0, max_value=9999)
        if not v.ok:
            v.flash(request)
            return redirect('add_mess_menu')

        # Model save() auto-calculates day, week_number, month, year
        MessMenu(date=date_obj, meal_time=meal_time, dish_name=dish_name, price=price).save()
        messages.success(request, f"{dish_name} added to the menu for {date_obj:%d %b %Y}.")
        return redirect('view_mess_menu')

    context = {
        'meal_choices': MessMenu.MEAL_CHOICES,
        'day_choices': MessMenu.DAY_CHOICES,
    }
    return render(request, 'mess_management/add_mess_menu.html', context)


@staff_member_required
def add_multiple_menu_items(request):
    if request.method == 'POST':
        from .validation import FormValidator
        v = FormValidator(request.POST)
        start_date_obj = v.date('start_date', 'Start date')
        end_date_obj = v.date('end_date', 'End date')
        meal_time = v.choice('meal_time', 'Meal', MessMenu.MEAL_CHOICES)
        dish_name = v.text('dish_name', 'Dish name', min_length=2, max_length=500)
        price = v.decimal('price', 'Price', min_value=0, max_value=9999)
        valid_days = [code for code, _ in MessMenu.DAY_CHOICES]
        days = [d for d in request.POST.getlist('days') if d in valid_days]
        if not days:
            v.error("Select at least one day of the week.")
        if start_date_obj and end_date_obj:
            if start_date_obj > end_date_obj:
                v.error("Start date must be before or equal to end date.")
            elif (end_date_obj - start_date_obj).days > 366:
                v.error("The date range can be at most one year.")
        if not v.ok:
            v.flash(request)
            return redirect('add_multiple_menu_items')

        created = 0
        current_date = start_date_obj
        while current_date <= end_date_obj:
            if current_date.strftime('%a').upper()[:3] in days:
                MessMenu(date=current_date, meal_time=meal_time, dish_name=dish_name, price=price).save()
                created += 1
            current_date += timedelta(days=1)

        if created:
            messages.success(request, f"{created} menu item{'s' if created != 1 else ''} added successfully!")
        else:
            messages.warning(request, "No dates in that range fall on the selected days, so nothing was added.")
        return redirect('view_mess_menu')

    context = {
        'meal_choices': MessMenu.MEAL_CHOICES,
        'day_choices': MessMenu.DAY_CHOICES,
    }
    return render(request, 'mess_management/add_mess_menu.html', context)

@login_required
def view_mess_menu(request):
    today = timezone.now().date()
    selected_week = request.GET.get('week')
    selected_month = request.GET.get('month')
    selected_year = request.GET.get('year', str(today.year))

    # Handle selected month or week or default to this week
    if selected_month and selected_year:
        year = int(selected_year)
        month_num = datetime.strptime(selected_month, '%B').month
        start_date = date(year, month_num, 1)
        end_date = date(year + 1, 1, 1) - timedelta(days=1) if month_num == 12 else date(year, month_num + 1, 1) - timedelta(days=1)
        title = f"Mess Menu for {selected_month} {selected_year}"
    elif selected_week:
        year, week = map(int, selected_week.split('-W'))
        start_date = datetime.strptime(f'{year}-W{week}-1', '%Y-W%W-%w').date()
        end_date = start_date + timedelta(days=6)
        title = f"Mess Menu for Week {week}, {year}"
    else:
        start_date = today - timedelta(days=today.weekday())
        end_date = start_date + timedelta(days=6)
        title = "This Week's Mess Menu"

    # Fetch menu items for the selected date range
    menu_items = MessMenu.objects.filter(date__gte=start_date, date__lte=end_date)

    days_of_week = ['MON', 'TUE', 'WED', 'THU', 'FRI', 'SAT', 'SUN']
    meal_times = ['BF', 'LN', 'ET', 'DN']  # Updated to remove 'MB'

    # Populate the menu for each day and meal time
    structured_menu = {day: {meal: None for meal in meal_times} for day in days_of_week}
    for item in menu_items:
        if item.day in structured_menu and item.meal_time in structured_menu[item.day]:
            structured_menu[item.day][item.meal_time] = item

    current_year = today.year
    available_weeks = [(f"{current_year}-W{week}", f"Week {week}, {current_year}") for week in range(1, 53)]
    available_months = [(month_name, month_name) for month_name in ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']]

    context = {
        'title': title,
        'structured_menu': structured_menu,
        'days_of_week': days_of_week,
        'meal_times': meal_times,
        'meal_names': dict(MessMenu.MEAL_CHOICES),
        'day_names': dict(MessMenu.DAY_CHOICES),
        'available_weeks': available_weeks,
        'available_months': available_months,
        'current_week': f"{today.year}-W{today.isocalendar()[1]}",
        'current_month': today.strftime('%B'),
        'current_year': today.year,
        'years': range(current_year-1, current_year+2),
    }
    
    return render(request, 'mess_management/view_mess_menu.html', context)


# ===========================
# Mess Payment System
# Mess Bill
# Add Mess Payment 
# Mess account Book
# Stripe Payment Gateway For Mess  
# ===========================

@login_required
def stripe_success(request):
    """
    Handle successful Stripe payment and display success page for mess payments
    """
    session_id = request.GET.get('session_id')
    if not session_id:
        messages.error(request, "No payment session found.")
        return redirect('mess_bill')
    
    try:
        # Retrieve the session details
        stripe.api_key = settings.STRIPE_SECRET_KEY
        session = stripe.checkout.Session.retrieve(session_id)
        payment_intent = session.payment_intent
        
        # First try to find by session ID
        stripe_payment = StripePayment.objects.filter(
            stripe_session_id=session_id
        ).first()
        
        # If not found, try to find by payment intent ID
        if not stripe_payment:
            stripe_payment = StripePayment.objects.filter(
                stripe_payment_intent_id=payment_intent
            ).first()
        
        # If still not found, try to find by student ID from session metadata
        if not stripe_payment and 'student_id' in session.metadata:
            student_id = session.metadata.get('student_id')
            payment_type = session.metadata.get('payment_type', 'MESS')
            
            stripe_payment = StripePayment.objects.filter(
                student_id=student_id,
                payment_type=payment_type,
                status='PENDING',
                stripe_payment_intent_id__isnull=True
            ).order_by('-created_at').first()
            
            # If found, update the payment intent ID
            if stripe_payment:
                stripe_payment.stripe_payment_intent_id = payment_intent
                stripe_payment.save()
        
        # Initialize context for the template
        context = {
            'success': False,
            'message': "Payment was processed, but we couldn't find your payment record.",
            'amount': None,
        }
        
        if stripe_payment:
            # Complete the payment and create a payment record
            try:
                # Create a new mess payment record
                payment = MessPayment.objects.create(
                    student=stripe_payment.student,
                    amount=stripe_payment.amount,
                    payment_date=timezone.now(),
                    payment_method='STRIPE',
                    payment_note=f'Payment via Stripe (Transaction ID: {payment_intent})'
                )
                
                # Update the stripe payment status
                stripe_payment.status = 'COMPLETED'
                stripe_payment.stripe_payment_intent_id = payment_intent
                stripe_payment.save()
                
                # Apply the payment to unpaid bills (oldest first)
                remaining_amount = payment.amount
                unpaid_bills = MessBill.objects.filter(
                    student=stripe_payment.student,
                    paid_status=False
                ).order_by('bill_date')
                
                for bill in unpaid_bills:
                    if remaining_amount <= 0:
                        break
                        
                    if remaining_amount >= bill.amount_due:
                        # Pay the bill in full
                        bill.paid_status = True
                        bill.paid_amount = bill.amount_due
                        bill.payment = payment
                        bill.payment_date = timezone.now()
                        bill.save()
                        
                        remaining_amount -= bill.amount_due
                    else:
                        # Partial payment
                        bill.paid_amount = remaining_amount
                        bill.payment = payment
                        bill.payment_date = timezone.now()
                        bill.save()
                        
                        remaining_amount = 0
                
                # Set success context
                context = {
                    'success': True,
                    'message': "Payment successful!",
                    'amount': stripe_payment.amount,
                    'payment_date': payment.payment_date,
                    'student_name': f"{stripe_payment.student.F_Name} {stripe_payment.student.L_Name}",
                    'registration_number': stripe_payment.student.Registration_Number
                }
                
                # Store success message in session for account_book view
                request.session['payment_success_message'] = f"Payment of Pkr{stripe_payment.amount} successful!"
                
                messages.success(request, f"Payment of Pkr{stripe_payment.amount} successful!")
                
            except Exception as e:
                context['message'] = f"Error completing payment: {str(e)}"
                messages.error(request, f"Error completing payment: {str(e)}")
                # Log the error for debugging
                print(f"Payment completion error: {str(e)}")
        
        # Use the provided success.html template to show payment success
        return render(request, 'mess_bill_payment/payment_success.html', context)
        
    except Exception as e:
        messages.error(request, f"Error processing payment: {str(e)}")
        return redirect('mess_bill')


@login_required
def stripe_cancel(request):
    """
    Handle cancelled Stripe payment for mess payments
    """
    messages.info(request, "Payment was cancelled.")
    return redirect('mess_bill')


@csrf_exempt
def stripe_webhook(request):
    """
    Handle Stripe webhook events for mess payments
    """
    payload = request.body
    sig_header = request.META.get('HTTP_STRIPE_SIGNATURE')
    
    try:
        event = stripe.Webhook.construct_event(
            payload, sig_header, settings.STRIPE_WEBHOOK_SECRET
        )
    except ValueError as e:
        # Invalid payload
        return HttpResponse(status=400)
    except stripe.error.SignatureVerificationError as e:
        # Invalid signature
        return HttpResponse(status=400)
        
    # Handle the checkout.session.completed event
    if event['type'] == 'checkout.session.completed':
        session = event['data']['object']
        
        # Get the payment intent ID
        payment_intent_id = session.get('payment_intent')
        
        if payment_intent_id:
            # Find the corresponding stripe payment
            stripe_payment = StripePayment.objects.filter(
                stripe_payment_intent_id=payment_intent_id
            ).first()
            
            # If not found by payment intent, try using session id
            if not stripe_payment:
                stripe_payment = StripePayment.objects.filter(
                    stripe_session_id=session.id
                ).first()
            
            # If still not found, try using metadata
            if not stripe_payment and 'student_id' in session.metadata:
                student_id = session.metadata.get('student_id')
                payment_type = session.metadata.get('payment_type', 'MESS')
                
                stripe_payment = StripePayment.objects.filter(
                    student_id=student_id,
                    payment_type=payment_type,
                    status='PENDING'
                ).order_by('-created_at').first()
                
                # Update the payment intent ID if found
                if stripe_payment:
                    stripe_payment.stripe_payment_intent_id = payment_intent_id
                    stripe_payment.save()
            
            if stripe_payment and stripe_payment.status == 'PENDING':
                try:
                    # Create a new mess payment record
                    payment = MessPayment.objects.create(
                        student=stripe_payment.student,
                        amount=stripe_payment.amount,
                        payment_date=timezone.now(),
                        payment_method='STRIPE',
                        payment_note=f'Payment via Stripe webhook (Transaction ID: {payment_intent_id})'
                    )
                    
                    # Update the stripe payment status
                    stripe_payment.status = 'COMPLETED'
                    stripe_payment.save()
                    
                    # Apply the payment to unpaid bills (oldest first)
                    remaining_amount = payment.amount
                    unpaid_bills = MessBill.objects.filter(
                        student=stripe_payment.student,
                        paid_status=False
                    ).order_by('bill_date')
                    
                    for bill in unpaid_bills:
                        if remaining_amount <= 0:
                            break
                            
                        if remaining_amount >= bill.amount_due:
                            # Pay the bill in full
                            bill.paid_status = True
                            bill.paid_amount = bill.amount_due
                            bill.payment = payment
                            bill.payment_date = timezone.now()
                            bill.save()
                            
                            remaining_amount -= bill.amount_due
                        else:
                            # Partial payment
                            bill.paid_amount = remaining_amount
                            bill.payment = payment
                            bill.payment_date = timezone.now()
                            bill.save()
                            
                            remaining_amount = 0
                    
                except Exception as e:
                    # Log error but return success to Stripe
                    print(f"Error completing payment via webhook: {str(e)}")
    
    return HttpResponse(status=200)



@login_required
def create_stripe_checkout_session(request):
    """
    Create a Stripe checkout session for mess payment
    """
    if request.method != 'POST':
        messages.error(request, "Invalid request method.")
        return redirect('mess_bill')
    
    # Only students can make mess payments
    if not hasattr(request.user, 'student'):
        messages.error(request, "Only students can make mess payments.")
        return redirect('dashboard')
        
    student = request.user.student
    
    try:
        amount = float(request.POST.get('amount', 0))
        payment_type = request.POST.get('payment_type', 'MESS')
        
        if amount <= 0:
            messages.error(request, "Payment amount must be greater than zero.")
            return redirect('mess_bill')
            
        # Convert to paise/cents for Stripe (smallest currency unit)
        stripe_amount = int(amount * 100)
        
        # Set up Stripe
        stripe.api_key = settings.STRIPE_SECRET_KEY
        
        # Create a payment record in our database
        stripe_payment = StripePayment.objects.create(
            student=student,
            amount=amount,
            payment_type=payment_type,
            status='PENDING',
            created_at=timezone.now()
        )
        
        # Success and cancel URLs
        success_url = request.build_absolute_uri(reverse('stripe_success')) + '?session_id={CHECKOUT_SESSION_ID}'
        cancel_url = request.build_absolute_uri(reverse('stripe_cancel'))
        
        # Create Stripe checkout session
        checkout_session = stripe.checkout.Session.create(
            payment_method_types=['card'],
            line_items=[
                {
                    'price_data': {
                        'currency': 'inr',
                        'product_data': {
                            'name': f"Mess Payment - {student.F_Name} {student.L_Name}",
                            'description': f"Mess fee payment for {student.Registration_Number}",
                        },
                        'unit_amount': stripe_amount,
                    },
                    'quantity': 1,
                },
            ],
            mode='payment',
            success_url=success_url,
            cancel_url=cancel_url,
            metadata={
                'student_id': student.Student_ID,
                'payment_type': payment_type,
            }
        )
        
        # Save the session ID to our payment record
        stripe_payment.stripe_session_id = checkout_session.id
        stripe_payment.save()
        
        # Redirect to Stripe checkout
        return redirect(checkout_session.url)
        
    except ValueError:
        messages.error(request, "Invalid payment amount.")
        return redirect('mess_bill')
    except Exception as e:
        messages.error(request, f"Error creating payment: {str(e)}")
        return redirect('mess_bill')


def generate_daily_bill(student, date):
    """
    Generate or update a daily bill based on attendance for a specific date
    """
    # Get all attendance records for this student on this date where they were present
    attendance_records = MessAttendance.objects.filter(
        student=student,
        date=date,
        is_present=True
    )
    
    # Calculate total amount due
    total_amount = sum(record.price_charged for record in attendance_records)
    
    # Create or update the bill
    bill, created = MessBill.objects.get_or_create(
        student=student,
        bill_date=date,
        defaults={'amount_due': total_amount}
    )
    
    # If bill already existed, update the amount
    if not created:
        bill.amount_due = total_amount
        bill.save()
    
    return bill


@login_required
def mess_account_book(request, student_id=None):
    """
    View to display the mess account book for a specific student, including attendance, total cost,
    payment requests, and eligibility for payment requests.
    """
    # Check if student_id is provided; if not, show the logged-in user's account book
    if student_id is None:
        if hasattr(request.user, 'student'):
            student = request.user.student
        elif is_staff_role(request.user):
            return redirect('fee_management')  # Redirect to fee management if the user is staff
        else:
            return redirect('dashboard')  # Redirect to dashboard for non-students
    else:
        # Only staff can view other students' account books
        if not is_staff_role(request.user):
            return redirect('dashboard')
        student = get_object_or_404(Student, Student_ID=student_id)

    # Get the first and last day of the current month
    today = timezone.now().date()
    first_day = today.replace(day=1)

    if today.month == 12:
        last_day = today.replace(day=31)
    else:
        next_month = today.replace(month=today.month + 1, day=1)
        last_day = next_month - timezone.timedelta(days=1)

    # Get attendance records for the current month
    attendance_records = MessAttendance.objects.filter(
        student=student,
        date__range=[first_day, last_day]
    ).order_by('date')

    total_meals = 0
    total_cost = 0
    attendance_by_date = []

    # Process attendance records by date
    current_date = None
    daily_total = 0
    for record in attendance_records:
        # When the date changes, save the previous day's data
        if current_date and current_date != record.date:
            attendance_by_date.append({'date': current_date, 'daily_total': daily_total})
            daily_total = 0

        current_date = record.date

        # Assuming you have meal rates for each meal type
        breakfast_rate = 200
        lunch_rate = 300
        dinner_rate = 300

        # Calculate meal cost based on the meal type
        if record.meal_time == 'BF':
            meal_cost = breakfast_rate
        elif record.meal_time == 'LN':
            meal_cost = lunch_rate
        elif record.meal_time == 'DN':
            meal_cost = dinner_rate
        else:
            meal_cost = 0  # For any unexpected meal_time values

        # Add meal cost to daily total and accumulate total cost
        daily_total += meal_cost
        total_meals += 1
        total_cost += meal_cost

    # Append the last day's data if there were any records
    if current_date:
        attendance_by_date.append({'date': current_date, 'daily_total': daily_total})

    # Get payment requests for this student and calculate total paid and total due
    payment_requests = MessPaymentRequest.objects.filter(student=student).order_by('-request_date')
    total_paid = sum(payment.amount for payment in payment_requests if payment.status == 'APPROVED')
    total_due = total_cost - total_paid

    # Calculate attendance data to show progress bar and eligibility
    attendance_days = MessAttendance.objects.filter(
        student=student,
        is_present=True,
        date__gte=today - timezone.timedelta(days=30)
    ).values('date').distinct().count()

    # Calculate remaining days until payment eligibility
    days_until_payment = max(0, 5 - attendance_days)

    # Calculate attendance percentage based on attendance days
    attendance_percentage = (attendance_days / 5) * 100 if attendance_days >= 2 else 0

    # Check if the student is eligible for a payment request
    can_request_payment = attendance_days >= 5

    # Pass context data to the template
    context = {
        'student': student,
        'attendance_by_date': attendance_by_date,
        'total_meals': total_meals,
        'total_cost': total_cost,
        'total_paid': total_paid,
        'total_due': total_due,
        'attendance_days': attendance_days,
        'payment_requests': payment_requests,
        'days_until_payment': days_until_payment,
        'attendance_percentage': attendance_percentage,
        'can_request_payment': can_request_payment,  # Add eligibility to the context
    }

    # Render the template with the context data
    return render(request, 'mess_bill_payment/mess_account_book.html', context)



@login_required
def mess_bill(request):
    """
    View to display the mess bill for the current student.
    Shows attendance, bill breakdown, payment requests, and recent payments.
    """
    try:
        # Get the student associated with the current user
        student = Student.objects.get(user=request.user)
        
        # Calculate attendance for the last 30 days
        thirty_days_ago = timezone.now().date() - timedelta(days=30)
        today = timezone.now().date()
        
        # Get attendance records for the student in the last 30 days
        attendance_records = MessAttendance.objects.filter(
            student=student,
            date__gte=thirty_days_ago,
            date__lte=today
        ).order_by('-date')
        
        # Calculate the number of unique days the student has attended
        attendance_days = len(set(record.date for record in attendance_records if record.is_present))
        
        # Organize attendance by date with meal details
        attendance_by_date = []
        dates_processed = set()
        total_cost = Decimal('0.00')
        
        for record in attendance_records:
            if record.date in dates_processed:
                continue
                
            # Get all meals for this date
            day_meals = MessAttendance.objects.filter(
                student=student,
                date=record.date,
                is_present=True
            )
            
            # Create a meal dictionary
            meals = {}
            daily_total = Decimal('0.00')
            
            for meal in day_meals:
                meals[meal.meal_time] = meal.price_charged
                daily_total += meal.price_charged
            
            # Only add days with at least one meal
            if day_meals.exists():
                attendance_by_date.append({
                    'date': record.date,
                    'meals': meals,
                    'daily_total': daily_total
                })
                
                dates_processed.add(record.date)
                total_cost += daily_total
        
        # Get payment requests for this student
        payment_requests = MessPaymentRequest.objects.filter(
            student=student
        ).order_by('-request_date')
        
        # Get recent payments made by this student
        payments = MessPayment.objects.filter(
            student=student
        ).order_by('-payment_date')
        
        # Calculate total due - total cost minus total payments
        total_payments = sum(payment.amount for payment in payments)
        total_due = total_cost - total_payments if total_payments < total_cost else Decimal('0.00')
        
        context = {
            'student': student,
            'attendance_days': attendance_days,
            'attendance_by_date': attendance_by_date,
            'total_cost': total_cost,
            'payment_requests': payment_requests,
            'payments': payments,
            'total_due': total_due
        }
        
        return render(request, 'mess_bill_payment/mess_bill.html', context)
        
    except Student.DoesNotExist:
        messages.error(request, "Student profile not found.")
        return redirect('dashboard')


def is_admin(user):
    """Check if user is an admin or staff"""
    return is_staff_role(user)



MESS_REQUEST_METHODS = [
    ('CASH', 'Cash'),
    ('BANK', 'Bank Transfer'),
    ('OTHER', 'Other (mobile wallet / UPI)'),
]


def _mess_payment_method(value):
    """Map a request's payment method onto MessPayment.PAYMENT_METHODS (max 10 chars)."""
    value = (value or '').upper()
    if value in ('BANK_TRANSFER', 'BANK'):
        return 'BANK'
    if value in dict(MessPayment.PAYMENT_METHODS):
        return value
    return 'OTHER'


@login_required
def payment_request_form(request):
    """
    View for students to submit payment requests with proof of payment.
    """
    # Only students can make payment requests
    if not hasattr(request.user, 'student'):
        messages.error(request, "Only students can submit payment requests.")
        return redirect('dashboard')
    
    student = request.user.student
    
    # Calculate attendance days for the last 30 days
    thirty_days_ago = timezone.now().date() - timezone.timedelta(days=30)
    today = timezone.now().date()
    
    attendance_days = MessAttendance.objects.filter(
        student=student,
        date__gte=thirty_days_ago,
        date__lte=today,
        is_present=True
    ).values('date').distinct().count()

    # Check if the student has completed 5 days of attendance
    if attendance_days < 5:
        messages.error(request, "You need to complete at least 5 days of attendance before submitting a payment request.")
        return redirect('mess_bill')

    if request.method == 'POST':
        # Get the amount from the POST data
        amount = request.POST.get('amount')
        payment_method = request.POST.get('payment_method')
        transaction_id = request.POST.get('transaction_id', '')
        screenshot = request.FILES.get('payment_screenshot')
        
        # Check if amount is None or empty string
        if not amount:
            messages.error(request, "Please enter a valid amount.")
            return redirect('payment_request_form')
        if payment_method not in dict(MESS_REQUEST_METHODS) and payment_method not in ('BANK_TRANSFER', 'UPI'):
            messages.error(request, "Please choose a payment method.")
            return redirect('payment_request_form')
        if screenshot and not (getattr(screenshot, 'content_type', '') or '').startswith('image/'):
            messages.error(request, "The payment screenshot must be an image file.")
            return redirect('payment_request_form')
        if MessPaymentRequest.objects.filter(student=student, status='PENDING').exists():
            messages.warning(request, "You already have a payment request awaiting approval. Please wait for it to be processed.")
            return redirect('mess_bill')

        try:
            amount = Decimal(str(amount).strip())
            if not amount.is_finite() or amount <= 0 or amount > 1000000:
                raise ValueError("Amount out of range")
            amount = amount.quantize(Decimal('0.01'))
            
            # Create payment request
            payment_request = MessPaymentRequest.objects.create(
                student=student,
                amount=amount,
                payment_method=payment_method,
                transaction_id=transaction_id,
                status='PENDING',
                request_date=timezone.now()
            )
            
            # Save payment screenshot if provided
            if screenshot:
                payment_request.payment_screenshot = screenshot
                payment_request.save()
            
            # Get unpaid bills to associate with this payment request
            unpaid_bills = MessBill.objects.filter(
                student=student,
                paid_status=False
            )
            
            # Associate unpaid bills with this payment request
            for bill in unpaid_bills:
                payment_request.bills.add(bill)
            
            # Update milestone days
            payment_request.milestone_days = attendance_days
            payment_request.save()
            notify.notify_mess_payment_request(payment_request)
            
            messages.success(request, "Payment request submitted successfully. Awaiting approval.")
            return redirect('mess_bill')
            
        except (ValueError, ArithmeticError):
            messages.error(request, "Please enter a valid amount greater than 0.")
            return redirect('payment_request_form')
    
    # Get current month's dues for reference
    today = timezone.now().date()
    first_day = today.replace(day=1)
    
    # Calculate the last day of the current month
    if today.month == 12:
        last_day = today.replace(day=31)
    else:
        next_month = today.replace(month=today.month + 1, day=1)
        last_day = next_month - timezone.timedelta(days=1)
    
    # Calculate current dues from attendance records
    attendance_records = MessAttendance.objects.filter(
        student=student,
        date__range=[first_day, last_day],
        is_present=True
    )
    
    # Calculate total due from attendance records
    total_cost = sum(record.price_charged for record in attendance_records)
    
    # Get approved payments for this month
    approved_payments = MessPaymentRequest.objects.filter(
        student=student,
        request_date__date__range=[first_day, last_day],
        status='APPROVED'
    )
    
    total_paid = sum(payment.amount for payment in approved_payments)
    current_dues = total_cost - total_paid if total_paid < total_cost else 0
    
    # Calculate attendance for the last 30 days
    attendance_days = MessAttendance.objects.filter(
        student=student,
        date__gte=thirty_days_ago,
        date__lte=today,
        is_present=True
    ).values('date').distinct().count()
    
    # Check if student meets the attendance requirement
    days_until_eligible = max(0, 5 - attendance_days)
    
    context = {
        'student': student,
        'current_dues': current_dues,
        'attendance_days': attendance_days,
        'days_until_eligible': days_until_eligible,
        'is_eligible': attendance_days >= 5,
        'payment_methods': MESS_REQUEST_METHODS,
    }
    
    return render(request, 'mess_bill_payment/payment_request_form.html', context)

from django.db import models

@login_required
@staff_member_required
def admin_payment_requests(request):
    """
    View for admin to manage payment requests
    """
    # Get all payment requests sorted by status and date
    payment_requests = MessPaymentRequest.objects.all().order_by(
        'status', '-request_date'
    )

    # Apply filters if provided
    status_filter = request.GET.get('status', '')
    search_query = request.GET.get('search', '')
    
    if status_filter:
        payment_requests = payment_requests.filter(status=status_filter)
    
    if search_query:
        payment_requests = payment_requests.filter(
            Q(student__F_Name__icontains=search_query) | 
            Q(student__L_Name__icontains=search_query) |
            Q(student__Registration_Number__icontains=search_query)
        )
    
    # Remove duplicates using distinct if needed, based on primary key or specific attributes
    # You can modify this based on your requirement
    payment_requests = payment_requests.distinct('id')

    # Group payment requests by their status
    grouped_requests = {}
    for request_obj in payment_requests:
        status = request_obj.status
        if status not in grouped_requests:
            grouped_requests[status] = []
        grouped_requests[status].append(request_obj)

    context = {
        'grouped_requests': grouped_requests,
        'status_filter': status_filter,
        'search_query': search_query,
    }

    return render(request, 'mess_bill_payment/admin_payment_requests.html', context)



# Helper function to check if user is admin
def is_admin(user):
    """Check if user is an admin or staff"""
    return is_staff_role(user)

@login_required
@staff_member_required
def admin_payment_requests(request):
    """
    View for admin to manage payment requests
    """
    # Get all payment requests sorted by status and date
    payment_requests = MessPaymentRequest.objects.all().order_by(
        'status', '-request_date'
    )

    # Apply filters if provided
    status_filter = request.GET.get('status', '')
    search_query = request.GET.get('search', '')
    
    if status_filter:
        payment_requests = payment_requests.filter(status=status_filter)
    
    if search_query:
        payment_requests = payment_requests.filter(
            Q(student__F_Name__icontains=search_query) | 
            Q(student__L_Name__icontains=search_query) |
            Q(student__Registration_Number__icontains=search_query)
        )

    # Group payment requests by their status
    grouped_requests = {}
    for request_obj in payment_requests:
        status = request_obj.status
        if status not in grouped_requests:
            grouped_requests[status] = []
        grouped_requests[status].append(request_obj)

    context = {
        'grouped_requests': grouped_requests,
        'status_filter': status_filter,
        'search_query': search_query,
    }

    return render(request, 'mess_bill_payment/admin_payment_requests.html', context)

@login_required
@user_passes_test(is_admin)
def payment_request_details(request, request_id):
    """
    View detailed information about a payment request
    """
    payment_request = get_object_or_404(MessPaymentRequest, id=request_id)
    
    # Get attendance records for this student
    attendance_records = MessAttendance.objects.filter(
        student=payment_request.student,
        date__gte=payment_request.request_date - timezone.timedelta(days=30),
        date__lte=payment_request.request_date
    ).order_by('-date')
    
    # Get attendance days
    attendance_days = attendance_records.values('date').distinct().count()
    
    # Get meal details
    meal_details = []
    for record in attendance_records.filter(is_present=True):
        meal_details.append({
            'date': record.date,
            'meal_time': record.get_meal_time_display(),
            'price': record.price_charged
        })
    
    context = {
        'payment_request': payment_request,
        'attendance_days': attendance_days,
        'meal_details': meal_details,
    }
    
    return render(request, 'mess_bill_payment/payment_request_details.html', context)

@login_required
@staff_member_required
def process_payment_request(request, request_id):
    payment_request = get_object_or_404(MessPaymentRequest, id=request_id)
    
    if request.method == 'POST':
        action = request.POST.get('action')
        admin_note = (request.POST.get('admin_note', '') or '').strip()[:500]
        if not can_access_student(request.user, payment_request.student):
            return forbidden(request, message="This student is not in a residence assigned to you.")
        if payment_request.status != 'PENDING':
            messages.warning(request, f"This payment request was already {payment_request.get_status_display().lower()}.")
            return redirect('admin_payment_requests')
        if action not in ('approve', 'reject'):
            messages.error(request, "Choose approve or reject.")
            return redirect('process_payment_request', request_id=request_id)
        if action == 'reject' and not admin_note:
            messages.error(request, "Please give a reason when rejecting a payment request.")
            return redirect('process_payment_request', request_id=request_id)

        if action == 'approve':
            # Approve the payment request
            payment_request.status = 'APPROVED'
            payment_request.processed_date = timezone.now()
            payment_request.admin_note = admin_note
            payment_request.save()

            # Get all unpaid bills for this student
            unpaid_bills = MessBill.objects.filter(
                student=payment_request.student,
                paid_status=False
            ).order_by('bill_date')  # Ensure bills are processed in the order they were created
            
            remaining_amount = payment_request.amount
            
            # Process each bill until the payment amount is exhausted
            for bill in unpaid_bills:
                if remaining_amount <= 0:
                    break
                
                # Get the remaining amount due for this bill
                bill_due = bill.amount_due()
                
                if bill_due > 0:
                    # Determine payment amount for this bill
                    payment_amount = min(remaining_amount, bill_due)
                    
                    # Create a payment record for this specific bill
                    payment = MessPayment.objects.create(
                        student=payment_request.student,
                        bill=bill,  # Associate with this specific bill
                        amount=payment_amount,
                        payment_date=timezone.now(),
                        payment_method=_mess_payment_method(payment_request.payment_method),
                        payment_note=f'Payment request #{payment_request.id} approved. {admin_note}'[:255]
                    )
                    
                    # Update bill status if fully paid
                    if payment_amount >= bill_due:
                        bill.paid_status = True
                        bill.save(update_fields=['paid_status'])
                    
                    # Update remaining amount
                    remaining_amount -= payment_amount
            
            # If there's still remaining amount but no more bills,
            # create a payment with credit to the student's account
            if remaining_amount > 0:
                # Get the oldest bill (paid or unpaid) to associate the payment with
                any_bill = MessBill.objects.filter(
                    student=payment_request.student
                ).order_by('bill_date').first()
                
                if any_bill:
                    MessPayment.objects.create(
                        student=payment_request.student,
                        bill=any_bill,  # We need to associate with some bill
                        amount=remaining_amount,
                        payment_date=timezone.now(),
                        payment_method=_mess_payment_method(payment_request.payment_method),
                        payment_note=f'Payment request #{payment_request.id} approved (credit). {admin_note}'[:255]
                    )
            
            portal.mess_payment_decision(payment_request, approved=True, actor=request.user)
            messages.success(request, f"Payment request for {payment_request.student} approved successfully.")
            
        elif action == 'reject':
            # Reject the payment request
            payment_request.status = 'REJECTED'
            payment_request.processed_date = timezone.now()
            payment_request.admin_note = admin_note
            payment_request.save()
            
            portal.mess_payment_decision(payment_request, approved=False, actor=request.user)
            messages.info(request, f"Payment request for {payment_request.student} rejected.")
        
        return redirect('admin_payment_requests')
    
    # Display the payment request details
    context = {
        'payment_request': payment_request
    }
    
    return render(request, 'mess_bill_payment/process_payment_request.html', context)


@login_required
def student_mess_payment_details(request, student_id):
    """
    View detailed information about a student's mess payment details
    """
    # Get the student object using Student_ID field, not id
    student = get_object_or_404(Student, Student_ID=student_id)
    
    # Get the most recent payment request for this student (if any)
    payment_request = MessPaymentRequest.objects.filter(student=student).order_by('-request_date').first()
    
    if not payment_request:
        messages.warning(request, f"No payment requests found for {student.F_Name} {student.L_Name}")
        # Redirect to an appropriate page if there's no payment request
        return redirect('student_dashboard')  # Adjust this to an appropriate fallback page
    
    # Get attendance records for this student
    attendance_records = MessAttendance.objects.filter(
        student=student,
        date__gte=payment_request.request_date - timezone.timedelta(days=30),
        date__lte=payment_request.request_date
    ).order_by('-date')
    
    # Get attendance days
    attendance_days = attendance_records.values('date').distinct().count()
    
    # Get meal details
    meal_details = []
    for record in attendance_records.filter(is_present=True):
        meal_details.append({
            'date': record.date,
            'meal_time': record.get_meal_time_display(),
            'price': record.price_charged
        })
    
    context = {
        'payment_request': payment_request,
        'student': student,
        'attendance_days': attendance_days,
        'meal_details': meal_details,
    }
    return render(request, 'mess_bill_payment/student_mess_payment_details.html', context)

# ===========================
# Search Management Of Student 
# Search Student 
# ===========================
@login_required
@user_passes_test(is_staff_role)

def search_students(request):
    """JSON search used by the disciplinary-notice student picker (Select2 AJAX)."""
    query = (request.GET.get('q') or '').strip()
    results = []
    if len(query) >= 2:
        qs = scope_queryset(request.user, Student.objects.select_related('user'), 'Hostel_ID').filter(
            Q(F_Name__icontains=query) | Q(L_Name__icontains=query) |
            Q(Registration_Number__icontains=query) | Q(user__email__icontains=query)
        ).order_by('F_Name', 'L_Name')[:20]
        results = [{
            'id': st.pk,
            'full_name': f"{st.F_Name} {st.L_Name}".strip(),
            'registration_number': st.Registration_Number or '',
        } for st in qs]
    return JsonResponse({'students': results})

# ==========================
# Hostel Payment System
# Add Payment
# H Student Account Book
# Fee Management
# Stripe PaymnetGateway
# ==========================


# Modified Stripe payment view
@login_required
def add_payment(request):
    """
    View to display add payment form and create Stripe checkout session
    """
    if not hasattr(request.user, 'student'):
        messages.error(request, "You don't have a student profile.")
        return redirect('student_dashboard')
    
    student = request.user.student
    
    # Calculate room fee and total fee
    if hasattr(student, 'room_price') and student.room_price > 0:
        per_installment = student.room_price
    else:
        # Fallback to determine room price
        room = student.Room_ID
        if room:
            if hasattr(room, 'Price') and room.Price > 0:
                per_installment = room.Price
            elif hasattr(room, 'room_type_info') and room.room_type_info and hasattr(room.room_type_info, 'price'):
                per_installment = room.room_type_info.price
            else:
                # Default prices based on room type
                room_type = getattr(room, 'Room_Type', '')
                room_type_prices = {
                    "One Seater": 12000,
                    "Two Seater": 10000,
                    "Three Seater": 9000,
                    "Four Seater": 8000,
                    "Five Seater": 7500,
                    "Six Seater": 7000,
                    "Seven Seater": 6500,
                    "Eight Seater": 6000,
                    "Nine Seater": 5500,
                    "Ten Seater": 5000,
                    # Add default fallback
                    "Default": 5000
                }
                per_installment = room_type_prices.get(room_type, room_type_prices["Default"])
        else:
            per_installment = 5000  # Default if no room assigned
    
    # Total fee is 8 semesters * per_installment fee
    total_fee = per_installment * 8
    
    # Get all payments for this student to calculate paid amount
    payments = student.payments.filter(Fee_Status='PAID')
    total_paid = sum(payment.Amount_Paid for payment in payments)
    
    # Calculate remaining fee
    remaining_fee = total_fee - total_paid
    
    # If no remaining fee, redirect to account book
    if remaining_fee <= 0:
        messages.info(request, "All fees have been paid.")
        return redirect('account_book')
    
    # Find next unpaid semester
    all_payments = student.payments.all().order_by('Installment_Number')
    next_unpaid = None
    
    for payment in all_payments:
        if payment.Fee_Status != 'PAID':
            next_unpaid = payment
            break
    
    # Determine recommended payment amount (next installment or remaining balance)
    recommended_amount = min(per_installment, remaining_fee) if next_unpaid else remaining_fee
    
    if request.method == 'POST':
        amount = request.POST.get('amount')
        try:
            try:
                amount = round(float(amount), 2)
            except (TypeError, ValueError):
                raise ValueError("Enter the amount to pay as a number.")
            if amount != amount or amount in (float('inf'), float('-inf')):
                raise ValueError("Enter the amount to pay as a number.")
            if amount <= 0:
                raise ValueError("Amount must be greater than zero.")
            if amount > float(remaining_fee):
                raise ValueError(f"Amount cannot be greater than the remaining fee (Rs {remaining_fee:,.0f}).")
            if not settings.STRIPE_SECRET_KEY:
                raise ValueError("Online payment is not set up yet (STRIPE_SECRET_KEY is missing in .env). "
                                 "Please pay at the hostel office or ask the admin to configure Stripe.")

            # Create a payment intent
            stripe.api_key = settings.STRIPE_SECRET_KEY
            stripe_session = stripe.checkout.Session.create(
                payment_method_types=['card'],
                line_items=[{
                    'price_data': {
                        'currency': 'inr',  # Change to your currency
                        'product_data': {
                            'name': f'Hostel Fee Payment - {student.Registration_Number}',
                        },
                        'unit_amount': int(amount * 100),  # Amount in cents
                    },
                    'quantity': 1,
                }],
                mode='payment',
                success_url=request.build_absolute_uri(reverse('stripe_success')) + '?session_id={CHECKOUT_SESSION_ID}',
                cancel_url=request.build_absolute_uri(reverse('stripe_cancel')),
                metadata={
                    'student_id': student.Student_ID,
                    'registration_number': student.Registration_Number,
                    'next_unpaid_id': next_unpaid.Payment_ID if next_unpaid else None,  # Fixed: using Payment_ID instead of id
                    'next_semester': next_unpaid.Fee_Type if next_unpaid else None,
                },
            )
            
            # Create a record in StripePayment model - Use the fields actually in the model
            stripe_payment = StripePayment.objects.create(
                student=student,
                amount=amount,
                stripe_payment_intent_id=stripe_session.payment_intent,
                status='PENDING',
                # Store the semester information, not the payment record directly
                semester=next_unpaid.Fee_Type if next_unpaid else None
                # Don't set payment_record here as it will be created in complete_payment
            )
            
            # Redirect to Stripe checkout
            return redirect(stripe_session.url)
            
        except ValueError as e:
            messages.error(request, str(e))
        except stripe.error.StripeError as e:
            messages.error(request, f"Stripe error: {str(e)}")
    
    context = {
        'remaining_fee': remaining_fee,
        'per_installment': per_installment,
        'recommended_amount': recommended_amount,
        'next_semester': next_unpaid.Fee_Type if next_unpaid else "Remaining Balance"
    }
    
    return render(request, 'payment_management/add_payment.html', context)

def _after_fee_payment(stripe_payment, payment):
    """Emails after a Stripe hostel-fee payment completes (student, University Admin, Owner if large)."""
    try:
        notify.notify_fee_payment(
            stripe_payment.student,
            stripe_payment.amount,
            receipt_number=getattr(payment, 'Receipt_Number', ''),
            semester=getattr(payment, 'Fee_Type', '') or stripe_payment.semester or '',
            voucher_no=getattr(payment, 'Voucher_No', '') or '',
            method='Stripe (online)',
        )
    except Exception:
        logging.getLogger(__name__).exception("Fee payment email failed")


@login_required
def stripe_success(request):
    """
    Handle successful Stripe payment and display success page
    """
    session_id = request.GET.get('session_id')
    if not session_id:
        messages.error(request, "No payment session found.")
        return redirect('add_payment')
    
    try:
        # Retrieve the session details
        stripe.api_key = settings.STRIPE_SECRET_KEY
        session = stripe.checkout.Session.retrieve(session_id)
        payment_intent = session.payment_intent
        if getattr(session, 'payment_status', 'paid') != 'paid':
            messages.warning(request, "This payment has not been completed yet, so no installment was marked as paid.")
            return redirect('add_payment')
        
        # First try to find by payment intent ID
        stripe_payment = StripePayment.objects.filter(
            stripe_payment_intent_id=payment_intent
        ).first()
        
        # If not found, try to find by student ID from session metadata
        if not stripe_payment and 'student_id' in session.metadata:
            student_id = session.metadata.get('student_id')
            stripe_payment = StripePayment.objects.filter(
                student_id=student_id,
                status='PENDING',
                stripe_payment_intent_id__isnull=True
            ).order_by('-created_at').first()
            
            # If found, update the payment intent ID
            if stripe_payment:
                stripe_payment.stripe_payment_intent_id = payment_intent
                stripe_payment.save()
        
        # Initialize context for the template
        context = {
            'success': False,
            'message': "Payment was processed, but we couldn't find your payment record.",
            'amount': None,
            'receipt_number': None
        }
        
        if stripe_payment and get_user_role(request.user) == roles.STUDENT and stripe_payment.student.user_id != request.user.pk:
            # A student may only confirm their own payment.
            log_action(request, 'stripe_foreign_session', details=f"stripe payment {stripe_payment.pk}")
            return forbidden(request, message="This payment belongs to another student.")

        if stripe_payment:
            # Complete the payment and create a payment record
            try:
                already_paid = stripe_payment.status == 'COMPLETED'
                payment = stripe_payment.complete_payment(stripe_payment_intent_id=payment_intent)
                if not already_paid:
                    _after_fee_payment(stripe_payment, payment)
                
                # Set success context
                context = {
                    'success': True,
                    'message': "Payment successful!",
                    'amount': stripe_payment.amount,
                    'receipt_number': payment.Receipt_Number,
                    'semester': payment.Fee_Type,
                    'student_name': f"{stripe_payment.student.F_Name} {stripe_payment.student.L_Name}",
                    'registration_number': stripe_payment.student.Registration_Number
                }
                
                # Store success message in session for account_book view
                request.session['payment_success_message'] = f"Payment successful! Receipt number: {payment.Receipt_Number}"
                
                messages.success(request, f"Payment successful! Receipt number: {payment.Receipt_Number}")
                
                # Force refresh of student payment data
                Payment.update_student_fee_status(stripe_payment.student)
                
            except Exception as e:
                context['message'] = f"Error completing payment: {str(e)}"
                messages.error(request, f"Error completing payment: {str(e)}")
                # Log the error for debugging
                print(f"Payment completion error: {str(e)}")
        
        # Use the provided success.html template to show payment success
        return render(request, 'payment_management/success.html', context)
        
    except Exception as e:
        messages.error(request, f"Error processing payment: {str(e)}")
        return redirect('add_payment')   
@login_required
def stripe_cancel(request):
    """
    Handle cancelled Stripe payment
    """
    messages.info(request, "Payment was cancelled.")
    return redirect('add_payment')

@csrf_exempt
def stripe_webhook(request):
    """
    Handle Stripe webhook events
    """
    payload = request.body
    sig_header = request.META.get('HTTP_STRIPE_SIGNATURE')
    
    webhook_secret = getattr(settings, 'STRIPE_WEBHOOK_SECRET', '')
    if not webhook_secret:
        notify.notify_webhook_failure("STRIPE_WEBHOOK_SECRET is not set, so the webhook can't be verified.")
        return HttpResponse(status=400)
    try:
        event = stripe.Webhook.construct_event(
            payload, sig_header, webhook_secret
        )
    except ValueError as e:
        # Invalid payload
        notify.notify_webhook_failure("Invalid payload", str(e))
        return HttpResponse(status=400)
    except stripe.error.SignatureVerificationError as e:
        # Invalid signature
        notify.notify_webhook_failure("Signature verification failed", str(e))
        return HttpResponse(status=400)
        
    # Handle the checkout.session.completed event
    if event['type'] == 'checkout.session.completed':
        session = event['data']['object']
        
        # Get the payment intent ID
        payment_intent_id = session.get('payment_intent')
        
        if payment_intent_id:
            # Find the corresponding stripe payment
            stripe_payment = StripePayment.objects.filter(
                stripe_payment_intent_id=payment_intent_id
            ).first()
            
            # If not found by payment intent, try using metadata
            if not stripe_payment and 'student_id' in session.metadata:
                student_id = session.metadata.get('student_id')
                stripe_payment = StripePayment.objects.filter(
                    student_id=student_id,
                    status='PENDING'
                ).order_by('-created_at').first()
                
                # Update the payment intent ID if found
                if stripe_payment:
                    stripe_payment.stripe_payment_intent_id = payment_intent_id
                    stripe_payment.save()
            
            if stripe_payment and stripe_payment.status == 'PENDING':
                try:
                    # Complete the payment
                    payment = stripe_payment.complete_payment(stripe_payment_intent_id=payment_intent_id)
                    _after_fee_payment(stripe_payment, payment)
                except Exception as e:
                    # Log error but return success to Stripe
                    print(f"Error completing payment via webhook: {str(e)}")
                    notify.notify_webhook_failure("Could not complete payment", f"Stripe payment {stripe_payment.pk}: {e}")
    
    return HttpResponse(status=200)


@login_required
def account_book(request, student_id=None):
    # Get success message from session if available
    success_message = request.session.pop('payment_success_message', None)
    
    # If no student ID is provided and the user is a student, show their own account book
    if student_id is None:
        if hasattr(request.user, 'student'):
            student = request.user.student
        elif is_staff_role(request.user):
            messages.error(request, "Please select a student to view their account book.")
            return redirect('fee_management')
        else:
            messages.error(request, "You are not authorized to view this page.")
            return redirect('dashboard')
    else:
        # Only staff can view other students' account books
        if not is_staff_role(request.user):
            messages.error(request, "You are not authorized to view other students' account books.")
            return redirect('dashboard')
        student = get_object_or_404(Student, Student_ID=student_id)
    
    # Get all payments for the student, ordered by semester and payment date
    payments = student.payments.all().order_by('Fee_Type', 'Payment_Date')
    
    # Calculate fee details based on room
    if hasattr(student, 'room_price') and student.room_price > 0:
        per_installment = student.room_price
    else:
        # Fallback to determine room price
        room = student.Room_ID
        if room:
            if hasattr(room, 'Price') and room.Price > 0:
                per_installment = room.Price
            elif hasattr(room, 'room_type_info') and room.room_type_info and hasattr(room.room_type_info, 'price'):
                per_installment = room.room_type_info.price
            else:
                # Default prices based on room type
                room_type_prices = {
                    "One Seater": 12000,
                    "Two Seater": 10000,
                    "Three Seater": 9000,
                    "Four Seater": 8000,
                    "Five Seater": 7500,
                    "Six Seater": 7000,
                    "Seven Seater": 6500,
                    "Eight Seater": 6000,
                    "Nine Seater": 5500,
                    "Ten Seater": 5000,
                    # Add default fallback
                    "Default": 5000
                }
                per_installment = room_type_prices.get(room.Room_Type, room_type_prices["Default"])
        else:
            per_installment = 5000  # Default if no room assigned
    
    # Total fee is 8 semesters * per_installment fee
    total_fee = per_installment * 8
    
    # Get or update student's total_fee field
    if hasattr(student, 'total_fee') and student.total_fee > 0:
        total_fee = student.total_fee
    else:
        # If total_fee field exists but isn't set, update it
        if hasattr(student, 'total_fee'):
            student.total_fee = total_fee
            student.save()
    
    # Calculate total paid amount accurately
    paid_payments = payments.filter(Fee_Status='PAID')
    total_paid = sum(payment.Amount_Paid for payment in paid_payments)
    
    # Count unique paid semesters to handle duplicate payments for the same semester
    paid_semesters = set()
    for payment in paid_payments:
        if payment.Fee_Type:
            paid_semesters.add(payment.Fee_Type)
    
    # Set paid installments count based on unique semesters
    paid_installments = len(paid_semesters)
    
    # Calculate remaining fee
    remaining_fee = total_fee - total_paid
    
    # Generate the expected payments for each semester
    start_year = timezone.now().year
    semesters = []
    for i in range(4):
        semesters.extend([f'Fall-{start_year + i}', f'Spring-{start_year + i + 1}'])
    
    # Format payments for display, handling multiple payments per semester
    semester_payment_map = {}
    
    # First, collect all payments by semester
    for payment in payments:
        semester = payment.Fee_Type
        if semester not in semester_payment_map:
            semester_payment_map[semester] = []
        semester_payment_map[semester].append(payment)
    
    # Create the display list ensuring each semester is represented
    expected_payments = []
    for i, semester in enumerate(semesters[:8], 1):
        # Get all payments for this semester
        semester_payments = semester_payment_map.get(semester, [])
        
        # If no payments, create a placeholder
        if not semester_payments:
            expected_payments.append({
                'challan_no': f'{student.Registration_Number}-{i}',
                'semester': semester,
                'amount': per_installment,
                'status': 'UNPAID',
                'voucher_no': '',
                'payment_date': '',
                'payment_mode': '-'
            })
        else:
            # Add all payments for the semester, most recent first
            for payment in sorted(semester_payments, key=lambda p: p.Payment_Date or timezone.now(), reverse=True):
                expected_payments.append({
                    'challan_no': payment.Receipt_Number or f'{student.Registration_Number}-{i}',
                    'semester': semester,
                    'amount': payment.Amount_Paid,
                    'status': payment.Fee_Status,
                    'voucher_no': payment.Voucher_No or '',
                    'payment_date': payment.Payment_Date.strftime('%Y-%m-%d') if payment.Payment_Date else '',
                    'payment_mode': payment.Payment_Mode or '-'
                })
    
    # Sort payments by semester in chronological order
    expected_payments.sort(key=lambda p: (
        semesters.index(p['semester']) if p['semester'] in semesters else 999,
        p['status'] != 'PAID'  # Show paid first
    ))
    
    # Include any Stripe payments in progress
    stripe_payments = StripePayment.objects.filter(student=student, status='PENDING')
    
    context = {
        'student': student,
        'total_fee': total_fee,
        'per_installment': per_installment,
        'paid_installments': f"{paid_installments}/8",
        'remaining_fee': remaining_fee,
        'payments': expected_payments,
        'stripe_payments': stripe_payments,
        'success_message': success_message
    }
    
    return render(request, 'payment_management/account_book.html', context)

@login_required
def fee_management(request):
    """
    View function to display and manage student fee information.
    Provides search functionality and fee status summaries.
    """
    # Fetch all students with related data to minimize database queries
    students = Student.objects.all().select_related(
        'user', 'Room_ID', 'Hostel_ID', 'Room_ID__room_type_info'
    ).prefetch_related('payments')
    
    # Implement search functionality across multiple fields
    search_query = request.GET.get('search', '')
    if search_query:
        students = students.filter(
            Q(F_Name__icontains=search_query) | 
            Q(L_Name__icontains=search_query) | 
            Q(user__email__icontains=search_query) | 
            Q(Department__icontains=search_query) |
            Q(Registration_Number__icontains=search_query)
        )
    
    # Initialize counters for summary statistics
    total_students = students.count()
    fully_paid = 0
    partially_paid = 0
    not_paid = 0
    total_fees_expected = 0
    total_fees_collected = 0
    
    # Calculate fee status and amounts for each student
    for student in students:
        # Make sure each student has accurate fee status by recalculating
        student.calculate_remaining_fee()
        
        # Update fee status based on payments
        Payment.update_student_fee_status(student)
        
        # Get room price
        room_price = student.get_per_semester_fee()
        
        # Get total fee (should now be updated in the DB)
        total_fee = student.total_fee
        total_fees_expected += total_fee
        
        # Get total paid amount (should now be updated in the DB)
        total_paid = student.total_paid_amount
        total_fees_collected += total_paid
        
        # Calculate remaining fee
        remaining_fee = max(0, total_fee - total_paid)
        
        # Set fee related attributes on student object for template display
        student.room_price_display = room_price
        student.total_fee_display = total_fee
        student.total_paid_display = total_paid
        student.remaining_fee_display = remaining_fee
        
        # Calculate paid installments - FIXED: Only count actual paid installments
        paid_payments = student.payments.filter(Fee_Status='PAID')
        student.paid_installments = paid_payments.count()
        
        # FIXED: Only display the actual number of paid installments, not all payments
        # student.paid_installments_display = f"{paid_payments.count()}/8"
        
        # Map the choice value to display value
        fee_status_mapping = dict(Student.PAYMENT_STATUS_CHOICES)
        student.fee_status_display = fee_status_mapping.get(student.fee_status, student.fee_status)
        
        # Set CSS class based on fee status
        if student.fee_status == 'FULLY_PAID':
            student.status_class = 'status-paid'
            fully_paid += 1
        elif student.fee_status == 'PARTIALLY_PAID':
            student.status_class = 'status-pending' 
            partially_paid += 1
        else:  # NOT_PAID
            student.status_class = 'status-unpaid'
            not_paid += 1
    
    # Apply sorting if requested
    sort_by = request.GET.get('sort', 'name')  # Default sort by name
    if sort_by == 'name':
        students = sorted(students, key=lambda s: f"{s.F_Name} {s.L_Name}")
    elif sort_by == 'fee_status':
        # Sort by payment status priority: NOT_PAID, PARTIALLY_PAID, FULLY_PAID
        status_priority = {'NOT_PAID': 0, 'PARTIALLY_PAID': 1, 'FULLY_PAID': 2}
        students = sorted(students, key=lambda s: status_priority.get(s.fee_status, 0))
    elif sort_by == 'remaining_fee':
        students = sorted(students, key=lambda s: s.remaining_fee_display, reverse=True)
    
    # Calculate fee collection percentage
    collection_percentage = (total_fees_collected / total_fees_expected * 100) if total_fees_expected > 0 else 0
    
    # Return the rendered template with context data
    return render(request, 'payment_management/fee_management.html', {
        'students': students,
        'search_query': search_query,
        'total_students': total_students,
        'fully_paid_count': fully_paid,
        'partially_paid_count': partially_paid,
        'not_paid_count': not_paid,
        'total_fees_expected': total_fees_expected,
        'total_fees_collected': total_fees_collected,
        'collection_percentage': round(collection_percentage, 2),
        'sort_by': sort_by
    })

def save(self, *args, **kwargs):
    """
    Generate Voucher number only for PAID payments and update the student's fee status.
    """
    # For paid payments, ensure voucher number and payment date
    if self.Fee_Status == 'PAID':
        if not self.Voucher_No or self.Voucher_No is None:
            # Generate voucher number for paid payments
            self.Voucher_No = f'STRIPE-{self.Student_ID.Registration_Number}-{self.Installment_Number}'
            
        # Ensure payment date exists
        if not self.Payment_Date:
            self.Payment_Date = timezone.now()
    
    super().save(*args, **kwargs)
    
    # Update student's payment information and status
    self.update_student_payment_info()
    
    # ADDED: Clear any cached display elements that might cause inconsistency
    if hasattr(self.Student_ID, 'paid_installments'):
        delattr(self.Student_ID, 'paid_installments')
    if hasattr(self.Student_ID, 'status_class'):
        delattr(self.Student_ID, 'status_class')

def _get_room_price(student):
    """
    Utility function to get room price for the student.
    """
    if hasattr(student, 'room_price') and student.room_price > 0:
        return student.room_price
    else:
        room = student.Room_ID
        if room:
            if hasattr(room, 'Price') and room.Price > 0:
                return room.Price
            elif hasattr(room, 'room_type_info') and room.room_type_info:
                return room.room_type_info.price
        return 5000  # Default room price if no specific price is available




    """
    Helper function to determine room price for a student.
    Returns the room price per semester based on available data.
    """
    # Check if student has room_price field set
    if hasattr(student, 'room_price') and student.room_price > 0:
        return float(student.room_price)
    
    # Check if student is assigned to a room
    if student.Room_ID:
        room = student.Room_ID
        
        # Try to get price directly from Room
        if hasattr(room, 'Price') and room.Price > 0:
            return float(room.Price)
        
        # Try to get price from room_type_info
        if hasattr(room, 'room_type_info') and room.room_type_info and hasattr(room.room_type_info, 'price'):
            return float(room.room_type_info.price)
        
        # Fallback to room type prices dictionary
        room_type_prices = {
            "One Seater": 12000,
            "Two Seater": 10000,
            "Three Seater": 9000,
            "Four Seater": 8000,
            "Five Seater": 7500,
            "Six Seater": 7000,
            "Seven Seater": 6500,
            "Eight Seater": 6000,
            "Nine Seater": 5500,
            "Ten Seater": 5000,
            "Default": 5000
        }
        return float(room_type_prices.get(room.Room_Type, room_type_prices["Default"]))
    
    # Default price if no room assigned
    return 5000.0
    # Fetch all students along with their payments, room, and hostel info
    students = Student.objects.all().prefetch_related('payments', 'Room_ID', 'Hostel_ID')
    
    # Implement search functionality based on multiple fields
    search_query = request.GET.get('search', '')
    if search_query:
        students = students.filter(
            Q(F_Name__icontains=search_query) | 
            Q(L_Name__icontains=search_query) | 
            Q(user__email__icontains=search_query) | 
            Q(Department__icontains=search_query) |
            Q(Registration_Number__icontains=search_query)
        )
    
    # Calculate fee status and amounts for each student
    for student in students:
        # Get room price
        if hasattr(student, 'room_price') and student.room_price > 0:
            room_price = student.room_price
        elif student.Room_ID:
            room = student.Room_ID
            if hasattr(room, 'Price') and room.Price > 0:
                room_price = room.Price
            elif hasattr(room, 'room_type_info') and room.room_type_info:
                room_price = room.room_type_info.price
            else:
                room_type_prices = {
                    "One Seater": 12000,
                    "Two Seater": 10000,
                    "Three Seater": 9000,
                    "Four Seater": 8000,
                    "Five Seater": 7500,
                    "Six Seater": 7000,
                    "Seven Seater": 6500,
                    "Eight Seater": 6000,
                    "Nine Seater": 5500,
                    "Ten Seater": 5000,
                    "Default": 5000
                }
                room_price = room_type_prices.get(room.Room_Type, room_type_prices["Default"])
        else:
            room_price = 5000
            
        # Calculate total fee (8 semesters)
        total_fee = room_price * 8
        
        # Calculate total paid amount
        paid_payments = student.payments.filter(Fee_Status='PAID')
        total_paid = sum(payment.Amount_Paid for payment in paid_payments)
        
        # Set fee related attributes on student
        student.room_price_display = room_price
        student.total_fee_display = total_fee
        student.total_paid_display = total_paid
        student.remaining_fee_display = total_fee - total_paid
        
        # Update fee status display
        if total_paid >= total_fee:
            student.fee_status_display = 'FULLY_PAID'
            student.status_class = 'status-paid'
        elif total_paid > 0:
            student.fee_status_display = 'PARTIALLY_PAID'
            student.status_class = 'status-pending'
        else:
            student.fee_status_display = 'NOT_PAID'
            student.status_class = 'status-unpaid'
        
        # Count paid installments
        student.paid_installments = paid_payments.count()
    
    # Calculate summary statistics
    total_students = students.count()
    fully_paid = sum(1 for student in students if student.fee_status_display == 'FULLY_PAID')
    partially_paid = sum(1 for student in students if student.fee_status_display == 'PARTIALLY_PAID')
    not_paid = sum(1 for student in students if student.fee_status_display == 'NOT_PAID')
    
    # Return the fee management view with students and search query
    return render(request, 'payment_management/fee_management.html', {
        'students': students,
        'search_query': search_query,
        'total_students': total_students,
        'fully_paid_count': fully_paid,
        'partially_paid_count': partially_paid,
        'not_paid_count': not_paid
    })
    
    
    
    # For fingerprint enrollment



from base64 import b64decode

@login_required
def enroll_fingerprint(request):
    """View for already approved members to enroll or update their fingerprint"""
    
    # Check if the student has a mess membership
    try:
        membership = MessMembership.objects.get(
            student=request.user.student,
            approved=True
        )
    except MessMembership.DoesNotExist:
        messages.error(request, "You must have an approved mess membership to enroll your fingerprint.")
        return redirect('apply_for_mess')
    
    # Check current fingerprint status
    try:
        fingerprint = Fingerprint.objects.get(student=request.user.student)
        fingerprint_exists = True
        fingerprint_date = fingerprint.created_at
    except Fingerprint.DoesNotExist:
        fingerprint_exists = False
        fingerprint_date = None
    
    if request.method == 'POST':
        fingerprint_data = request.POST.get('fingerprint_data')
        
        if fingerprint_data:
            try:
                # Decode base64 data if the fingerprint data is in base64 format
                fingerprint_binary_data = b64decode(fingerprint_data)
                
                # Create or update fingerprint record
                fingerprint, created = Fingerprint.objects.update_or_create(
                    student=request.user.student,
                    defaults={'fingerprint_template': fingerprint_binary_data}
                )
                
                # Link fingerprint to the student's mess membership if not already linked
                if membership.fingerprint is None:
                    membership.fingerprint = fingerprint
                    membership.save()
                
                messages.success(request, "Fingerprint successfully enrolled!")
                return redirect('mess_status')
            except Exception as e:
                messages.error(request, f"Error enrolling fingerprint: {str(e)}")
        else:
            messages.error(request, "No fingerprint data received. Please scan your fingerprint.")
    
    context = {
        'membership': membership,
        'fingerprint_exists': fingerprint_exists,
        'fingerprint_date': fingerprint_date,
    }
    
    return render(request, 'mess_management/enroll_fingerprint.html', context)


# For fingerprint-based attendance marking
@staff_member_required
def fingerprint_attendance(request):
    """View for staff to mark student attendance using fingerprints"""
    if request.method == 'POST':
        try:
            # Import the digitalpersona library inside the function
            import digitalpersona
            
            # Initialize the fingerprint device
            fingerprint_device = digitalpersona.Device()
            
            # Capture fingerprint for verification
            capture_data = fingerprint_device.capture()
            
            if not capture_data:
                messages.error(request, "Failed to capture fingerprint. Please try again.")
                return redirect('fingerprint_attendance')
            
            # Get meal time from form
            meal_time = request.POST.get('meal_time')
            if not meal_time:
                messages.error(request, "Please select a meal time.")
                return redirect('fingerprint_attendance')
            
            # Identify the student by matching fingerprint
            found_student = None
            found_fingerprint = None
            
            # Get all fingerprints and try to match
            fingerprints = Fingerprint.objects.all()
            for fingerprint in fingerprints:
                # Use digitalpersona to verify fingerprint match
                match_result = digitalpersona.verify(fingerprint.fingerprint_template, capture_data)
                if match_result:
                    found_fingerprint = fingerprint
                    found_student = fingerprint.student
                    break
            
            if not found_student:
                messages.error(request, "No matching fingerprint found. Please try again or enroll this fingerprint.")
                return redirect('fingerprint_attendance')
            
            # Check if student is an approved mess member
            membership = MessMembership.objects.filter(
                student=found_student,
                approved=True,
                is_active=True
            ).first()
            
            if not membership:
                messages.error(request, f"Student {found_student.F_Name} {found_student.L_Name} is not an active mess member.")
                return redirect('fingerprint_attendance')
            
            # Check if attendance for this meal has already been marked today
            today = timezone.now().date()
            existing_attendance = MessAttendance.objects.filter(
                student=found_student,
                date=today,
                meal_time=meal_time
            ).exists()
            
            if existing_attendance:
                messages.warning(request, f"{found_student.F_Name} {found_student.L_Name} has already marked attendance for this meal today.")
                return redirect('fingerprint_attendance')
            
            # Get current meal price from menu
            menu_item = MessMenu.objects.filter(meal_time=meal_time, date=today).first()
            price = menu_item.price if menu_item else 0
            
            # Create attendance record
            MessAttendance.objects.create(
                student=found_student,
                date=today,
                meal_time=meal_time,
                is_present=True,
                price_charged=price
            )
            
            messages.success(request, f"Attendance for {found_student.F_Name} {found_student.L_Name} marked successfully for {dict(MessMenu.MEAL_CHOICES)[meal_time]}!")
        
        except ImportError:
            messages.error(request, "Fingerprint system is not available. Please contact the administrator.")
        except Exception as e:
            messages.error(request, f"Error processing fingerprint: {str(e)}")
    
    # Get all meal times for the form
    meal_times = [
        {'code': 'BF', 'name': 'Breakfast'},
        {'code': 'LN', 'name': 'Lunch'},
        {'code': 'ET', 'name': 'Evening Tea'},
        {'code': 'DN', 'name': 'Dinner'}
    ]
    
    return render(request, 'mess_bill_payment/fingerprint_attendance.html', {'meal_times': meal_times})

@login_required
def fingerprint_status(request):
    student = request.user.student
    
    # Check if student has a fingerprint enrolled
    try:
        fingerprint = Fingerprint.objects.get(student=student)
        fingerprint_enrolled = True
        enrollment_date = fingerprint.created_at
    except Fingerprint.DoesNotExist:
        fingerprint_enrolled = False
        enrollment_date = None
    
    # Check mess membership status
    try:
        membership = MessMembership.objects.get(
            student=student,
            approved=True,
            is_active=True
        )
        has_membership = True
    except MessMembership.DoesNotExist:
        has_membership = False
    
    context = {
        'fingerprint_enrolled': fingerprint_enrolled,
        'enrollment_date': enrollment_date,
        'has_membership': has_membership
    }
    
    return render(request, 'mess_bill_payment/fingerprint_status.html', context)

"""
Views added for the four-role system:

  * role_dashboard_redirect      /hostel/dashboard/ -> the signed-in user's own dashboard
  * platform_owner_dashboard     system-wide counts, recent registrations and activity
  * platform_owner_users         list every account, change roles, activate/deactivate
  * platform_owner_audit_log     audit log and email (notification) log
  * platform_owner_export        CSV exports of users, audit log and email log
  * manage_wardens               University Admin: assign hostels to Wardens, activate/deactivate
  * warden_dashboard             residence-focused dashboard for the Warden's assigned hostels

Access is enforced in urls.py with the decorators from hostel/roles.py.
"""
import csv

from django.contrib import messages
from django.contrib.auth.models import User
from django.core.paginator import Paginator
from django.db.models import Count, Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from . import roles
from .models import (
    Admin, AuditLog, Complaint, Hostel, MessAttendance, MessMembership,
    NoticeBoard, NotificationLog, Payment, Profile, Room, Student, StripePayment, VisitorRequest,
)
from .roles import get_user_role, role_label, scope_queryset, set_user_role, warden_hostel_ids
from .utils import email as notify
from .utils import portal_notifications as portal
from .utils.audit import log_action


def role_dashboard_redirect(request):
    """Old /hostel/dashboard/ links keep working: send each user to their own dashboard."""
    if not request.user.is_authenticated:
        return redirect('login')
    role = get_user_role(request.user)
    if role is None:
        return roles.forbidden(request, message="No role is assigned to this account yet. Please contact the administration office.")
    return redirect(roles.ROLE_DASHBOARD_URL[role])


def _role_counts():
    counts = dict(Profile.objects.exclude(role='').values_list('role').annotate(n=Count('id')))
    counts[roles.PLATFORM_OWNER] = User.objects.filter(is_superuser=True).count()
    return counts


# ---------------------------------------------------------------- Platform Owner

def platform_owner_dashboard(request):
    paid = Payment.objects.filter(Fee_Status='PAID').aggregate(total=Sum('Amount_Paid'), n=Count('Payment_ID'))
    stripe_done = StripePayment.objects.filter(status='COMPLETED').aggregate(total=Sum('amount'), n=Count('id'))
    role_counts = _role_counts()
    rooms = Room.objects.aggregate(capacity=Sum('Capacity'), allotted=Sum('Students_Alloted'), n=Count('Room_ID'))

    stats = [
        ('Hostels', Hostel.objects.count(), 'fa-building', 'list_hostels'),
        ('Rooms', rooms['n'] or 0, 'fa-bed', 'list_rooms'),
        ('Students', Student.objects.count(), 'fa-user-graduate', 'list_students'),
        ('Wardens', role_counts.get(roles.WARDEN, 0), 'fa-user-shield', 'manage_wardens'),
        ('University Admins', role_counts.get(roles.UNIVERSITY_ADMIN, 0), 'fa-user-tie', 'platform_owner_users'),
        ('Platform Owners', role_counts.get(roles.PLATFORM_OWNER, 0), 'fa-crown', 'platform_owner_users'),
        ('Fee collected', f"Rs. {paid['total'] or 0:,.0f}", 'fa-money-bill-wave', 'fee_management'),
        ('Stripe transactions', f"{stripe_done['n'] or 0} (Rs. {stripe_done['total'] or 0:,.0f})", 'fa-credit-card', 'account_book'),
        ('Mess members', MessMembership.objects.filter(approved=True, is_active=True).count(), 'fa-utensils', 'admin_mess_management'),
        ('Complaints', Complaint.objects.count(), 'fa-exclamation-circle', 'list_complaints'),
        ('Visitor requests', VisitorRequest.objects.count(), 'fa-user-check', 'admin_manage_visitor_requests'),
        ('Emails sent', NotificationLog.objects.filter(status=NotificationLog.STATUS_SENT).count(), 'fa-envelope', 'platform_owner_audit_log'),
    ]
    context = {
        'stats': stats,
        'occupancy': {'capacity': rooms['capacity'] or 0, 'allotted': rooms['allotted'] or 0},
        'failed_emails': NotificationLog.objects.filter(status=NotificationLog.STATUS_FAILED).count(),
        'pending_accounts': User.objects.filter(is_active=False).count(),
        'recent_users': User.objects.order_by('-date_joined')[:8],
        'recent_audit': AuditLog.objects.select_related('actor', 'target_user')[:12],
        'role_label': role_label,
    }
    for u in context['recent_users']:
        u.role_label = role_label(get_user_role(u))
    return render(request, 'roles/platform_owner_dashboard.html', context)


def platform_owner_users(request):
    if request.method == 'POST':
        target = get_object_or_404(User, pk=request.POST.get('user_id'))
        action = request.POST.get('action')
        if target.pk == request.user.pk:
            messages.error(request, "You can't change your own role or status here. Ask another Platform Owner, or use `python manage.py set_role`.")
            return redirect(request.get_full_path())

        if action == 'change_role':
            new_role = request.POST.get('role')
            old_role = get_user_role(target)
            if new_role not in roles.ALL_ROLES:
                messages.error(request, "Unknown role.")
            elif new_role == old_role:
                messages.info(request, f"{target.username} is already {role_label(new_role)}.")
            elif new_role == roles.STUDENT and not Student.objects.filter(user=target).exists():
                messages.error(request, "This account has no student record, so it can't be made a Student. Admit it from Students > Add Student instead.")
            else:
                set_user_role(target, new_role)
                if new_role == roles.UNIVERSITY_ADMIN and not Admin.objects.filter(Email__iexact=target.email).exists() and target.email:
                    Admin.objects.create(Name=target.get_full_name() or target.username, Email=target.email,
                                         Password=target.password, Contact_Information=target.email,
                                         Admin_Role='University Admin')
                log_action(request, 'role_change', target_user=target,
                           details=f"{role_label(old_role)} -> {role_label(new_role)}")
                notify.notify_role_change(request.user, target, old_role, new_role)
                messages.success(request, f"{target.username} is now {role_label(new_role)}.")
        elif action in ('activate', 'deactivate'):
            target.is_active = action == 'activate'
            target.save(update_fields=['is_active'])
            log_action(request, f'account_{action}', target_user=target)
            notify.notify_account_status(target, target.is_active, actor=request.user)
            messages.success(request, f"{target.username} was {action}d.")
        return redirect(request.get_full_path())

    users = User.objects.select_related('profile').order_by('-date_joined')
    role_filter = request.GET.get('role', '')
    q = request.GET.get('q', '').strip()
    if q:
        users = users.filter(Q(username__icontains=q) | Q(email__icontains=q) |
                             Q(first_name__icontains=q) | Q(last_name__icontains=q))
    if role_filter == roles.PLATFORM_OWNER:
        users = users.filter(is_superuser=True)
    elif role_filter == 'NONE':
        users = users.filter(is_superuser=False).filter(Q(profile__isnull=True) | Q(profile__role=''))
    elif role_filter in roles.ALL_ROLES:
        users = users.filter(is_superuser=False, profile__role=role_filter)
    elif role_filter == 'INACTIVE':
        users = users.filter(is_active=False)

    page = Paginator(users, 25).get_page(request.GET.get('page'))
    for u in page:
        u.role = get_user_role(u)
        u.role_label = role_label(u.role)
    return render(request, 'roles/platform_owner_users.html', {
        'page_obj': page,
        'role_choices': [(r, role_label(r)) for r in roles.ALL_ROLES],
        'role_filter': role_filter,
        'q': q,
    })


def platform_owner_audit_log(request):
    tab = request.GET.get('tab', 'audit')
    if tab == 'email':
        logs = NotificationLog.objects.select_related('related_user')
        event = request.GET.get('event', '')
        if event:
            logs = logs.filter(event=event)
        events = NotificationLog.objects.values_list('event', flat=True).distinct().order_by('event')
    else:
        logs = AuditLog.objects.select_related('actor', 'target_user')
        event = request.GET.get('event', '')
        if event:
            logs = logs.filter(action=event)
        events = AuditLog.objects.values_list('action', flat=True).distinct().order_by('action')
    page = Paginator(logs, 50).get_page(request.GET.get('page'))
    return render(request, 'roles/platform_owner_audit_log.html', {
        'tab': tab, 'page_obj': page, 'events': events, 'event': event,
    })


def platform_owner_export(request, kind):
    response = HttpResponse(content_type='text/csv')
    stamp = timezone.localtime().strftime('%Y%m%d-%H%M')
    response['Content-Disposition'] = f'attachment; filename="uniadmin-{kind}-{stamp}.csv"'
    writer = csv.writer(response)
    if kind == 'users':
        writer.writerow(['id', 'username', 'name', 'email', 'role', 'active', 'date_joined', 'last_login', 'assigned_hostels'])
        for u in User.objects.order_by('pk'):
            hostels = ''
            if hasattr(u, 'profile'):
                hostels = '; '.join(u.profile.assigned_hostels.values_list('Hostel_Name', flat=True))
            writer.writerow([u.pk, u.username, u.get_full_name(), u.email, role_label(get_user_role(u)),
                             u.is_active, u.date_joined, u.last_login, hostels])
    elif kind == 'audit':
        writer.writerow(['time', 'action', 'actor', 'target', 'details', 'ip'])
        for a in AuditLog.objects.select_related('actor', 'target_user'):
            writer.writerow([a.created_at, a.action, a.actor.username if a.actor else '',
                             a.target_user.username if a.target_user else '', a.details, a.ip_address or ''])
    elif kind == 'emails':
        writer.writerow(['time', 'event', 'status', 'recipients', 'subject', 'backend', 'error'])
        for n in NotificationLog.objects.all():
            writer.writerow([n.created_at, n.event, n.status, n.recipients, n.subject, n.backend, n.error])
    else:
        return HttpResponse(status=404)
    log_action(request, 'export', details=kind)
    portal.export(f"{kind} (CSV)", actor=request.user)
    return response


# ---------------------------------------------------------------- University Admin

def manage_wardens(request):
    """University Admins (and the Owner) assign residences to Wardens and approve/deactivate them.
    Only accounts with the Warden role can be changed here."""
    if request.method == 'POST':
        profile = get_object_or_404(Profile, user_id=request.POST.get('user_id'), role=roles.WARDEN)
        action = request.POST.get('action')
        if action == 'assign':
            ids = [int(i) for i in request.POST.getlist('hostels') if i.isdigit()]
            hostels = Hostel.objects.filter(Hostel_ID__in=ids)
            profile.assigned_hostels.set(hostels)
            names = ', '.join(h.Hostel_Name for h in hostels) or 'none'
            log_action(request, 'warden_hostels', target_user=profile.user, details=names)
            messages.success(request, f"{profile.user.username} now looks after: {names}.")
        elif action in ('activate', 'deactivate'):
            profile.user.is_active = action == 'activate'
            profile.user.save(update_fields=['is_active'])
            log_action(request, f'account_{action}', target_user=profile.user)
            notify.notify_account_status(profile.user, profile.user.is_active, actor=request.user)
            messages.success(request, f"{profile.user.username} was {action}d.")
        return redirect('manage_wardens')

    wardens = (Profile.objects.filter(role=roles.WARDEN).select_related('user')
               .prefetch_related('assigned_hostels').order_by('user__username'))
    return render(request, 'roles/manage_wardens.html', {
        'wardens': wardens,
        'hostels': Hostel.objects.order_by('Hostel_Name'),
    })


# ---------------------------------------------------------------- Warden

def warden_dashboard(request):
    hostel_ids = warden_hostel_ids(request.user) if roles.is_warden(request.user) else list(
        Hostel.objects.values_list('Hostel_ID', flat=True))
    hostels = Hostel.objects.filter(Hostel_ID__in=hostel_ids).order_by('Hostel_Name')

    occupancy = []
    for h in hostels:
        agg = Room.objects.filter(Hostel_ID=h).aggregate(capacity=Sum('Capacity'), allotted=Sum('Students_Alloted'),
                                                         rooms=Count('Room_ID'))
        capacity = agg['capacity'] or 0
        allotted = agg['allotted'] or 0
        occupancy.append({
            'hostel': h, 'rooms': agg['rooms'] or 0, 'capacity': capacity, 'allotted': allotted,
            'percent': round(allotted * 100 / capacity) if capacity else 0,
        })

    students = scope_queryset(request.user, Student.objects.all(), 'Hostel_ID')
    visitors = scope_queryset(request.user, VisitorRequest.objects.all(), 'student__Hostel_ID')
    memberships = scope_queryset(request.user, MessMembership.objects.all(), 'student__Hostel_ID')
    complaints = scope_queryset(request.user, Complaint.objects.all(), 'Student_ID__Hostel_ID')
    today = timezone.localdate()
    attendance_today = scope_queryset(request.user, MessAttendance.objects.filter(date=today), 'student__Hostel_ID')
    now = timezone.now()

    context = {
        'hostels': hostels,
        'no_hostels': roles.is_warden(request.user) and not hostel_ids,
        'occupancy': occupancy,
        'student_count': students.count(),
        'pending_visitors': visitors.filter(status='PENDING').select_related('student', 'visitor').order_by('-request_date')[:6],
        'pending_visitor_count': visitors.filter(status='PENDING').count(),
        'pending_mess_count': memberships.filter(approved=False, status='Pending').count(),
        'unread_complaint_count': complaints.filter(is_read=False).count(),
        'recent_complaints': complaints.select_related('Student_ID').order_by('-Created_At')[:6],
        'attendance_today': attendance_today.count(),
        'active_notices': NoticeBoard.objects.filter(Is_Active=True).filter(
            Q(Expiry_Date__isnull=True) | Q(Expiry_Date__gte=now)).count(),
    }
    return render(request, 'roles/warden_dashboard.html', context)


# =====================================================================
# Staff self-service profile (Warden / University Admin / Platform Owner)
# =====================================================================

ROLE_PERMISSIONS = {
    roles.PLATFORM_OWNER: [
        ('fas fa-users-cog', 'Manage every account and role'),
        ('fas fa-clipboard-list', 'Audit and email logs, platform exports'),
        ('fas fa-university', 'Full University Admin access'),
        ('fas fa-trash-alt', 'Delete students and records'),
    ],
    roles.UNIVERSITY_ADMIN: [
        ('fas fa-user-graduate', 'Admit students and assign hostels'),
        ('fas fa-building', 'Create hostels and rooms'),
        ('fas fa-coins', 'Fee management and payment approvals'),
        ('fas fa-user-shield', 'Manage wardens and their hostels'),
        ('fas fa-download', 'Student exports (PDF / CSV)'),
    ],
    roles.WARDEN: [
        ('fas fa-users', 'Students in assigned hostels'),
        ('fas fa-utensils', 'Mess menu, requests and attendance'),
        ('fas fa-user-check', 'Visitor approvals and complaints'),
        ('fas fa-bullhorn', 'Notices and disciplinary notices'),
    ],
}

PROFILE_URL_BY_ROLE = {
    roles.PLATFORM_OWNER: 'platform_owner_profile',
    roles.UNIVERSITY_ADMIN: 'university_admin_profile',
    roles.WARDEN: 'warden_profile',
    roles.STUDENT: 'std_profile',
}


def my_profile_redirect(request):
    """/hostel/profile/ -> the signed-in user's own profile page."""
    role = get_user_role(request.user)
    return redirect(PROFILE_URL_BY_ROLE.get(role, 'dashboard'))


def staff_profile(request):
    """Own profile for Warden, University Admin and Platform Owner.

    GET  shows the blue banner (photo, name, role, email) plus role-specific read-only info.
    POST (multipart, CSRF) validates StaffProfileForm and saves User + Profile together.
    Role, assigned hostels and permissions are read-only here.
    """
    from django.db import transaction
    from .forms import StaffProfileForm, PROFILE_PHOTO_MAX_MB

    user = request.user
    role = get_user_role(user)
    if role == roles.STUDENT:
        return redirect('std_profile')
    profile, _ = Profile.objects.get_or_create(user=user, defaults={'email_verified': True})
    url_name = PROFILE_URL_BY_ROLE.get(role, 'dashboard')

    if request.method == 'POST':
        form = StaffProfileForm(request.POST, request.FILES, user=user)
        if form.is_valid():
            data = form.cleaned_data
            old_photo = profile.photo.name if profile.photo else ''
            new_photo = data.get('photo')
            if new_photo and hasattr(new_photo, 'content_type'):
                profile.photo = new_photo
            elif data.get('remove_photo'):
                profile.photo = None
            profile.contact_info = data['contact_info'] or None
            profile.address = data['address']
            profile.bio = data['bio']
            profile.department = data['department']
            email_changed = (user.email or '').lower() != data['email']
            with transaction.atomic():
                user.first_name = data['first_name']
                user.last_name = data['last_name']
                if email_changed:
                    if '@' in (user.username or '') and \
                            not User.objects.filter(username__iexact=data['email']).exclude(pk=user.pk).exists():
                        user.username = data['email']
                    user.email = data['email']
                user.save()
                profile.save()
            current = profile.photo.name if profile.photo else ''
            if old_photo and old_photo != current:
                try:
                    profile.photo.storage.delete(old_photo)
                except Exception:  # a missing old file must never break the save
                    pass
            log_action(request, 'profile_updated', target_user=user,
                       details=f'{role_label(role)} updated own profile' + (' (email changed)' if email_changed else ''))
            messages.success(request, 'Your profile has been updated successfully.')
            return redirect(url_name)
        messages.error(request, 'Please correct the highlighted fields and try again.')
    else:
        form = StaffProfileForm(user=user, initial={
            'first_name': user.first_name,
            'last_name': user.last_name,
            'email': user.email,
            'contact_info': profile.contact_info or '',
            'department': profile.department,
            'address': profile.address,
            'bio': profile.bio,
        })

    context = {
        'form': form,
        'profile': profile,
        'role': role,
        'role_name': role_label(role),
        'profile_url_name': url_name,
        'photo_max_mb': PROFILE_PHOTO_MAX_MB,
        'permissions': ROLE_PERMISSIONS.get(role, []),
        'edit_mode': request.method == 'POST',
    }
    if role == roles.WARDEN:
        hostels = list(profile.assigned_hostels.all().order_by('Hostel_Name'))
        for h in hostels:
            h.student_count = Student.objects.filter(Hostel_ID=h).count()
            h.room_count = Room.objects.filter(Hostel_ID=h).count()
        context['assigned_hostels'] = hostels
    elif role == roles.UNIVERSITY_ADMIN:
        context['scope_stats'] = {
            'hostels': Hostel.objects.count(),
            'students': Student.objects.count(),
            'wardens': Profile.objects.filter(role=roles.WARDEN).count(),
        }
    elif role == roles.PLATFORM_OWNER:
        context['scope_stats'] = {
            'users': User.objects.count(),
            'active': User.objects.filter(is_active=True).count(),
            'audit_entries': AuditLog.objects.count(),
        }
    return render(request, 'roles/staff_profile.html', context)

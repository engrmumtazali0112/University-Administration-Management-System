"""
Role-based access control for UniAdmin.

Four roles, from most to least powerful:

    PLATFORM_OWNER    sees and controls everything (Django superusers are always owners)
    UNIVERSITY_ADMIN  university-level setup, fees, exports, analytics, warden accounts
    WARDEN            day-to-day residence work for the hostels assigned to them
    STUDENT           only their own data

Every route in hostel/urls.py is wrapped with one of the decorators below, so the
permission matrix lives in one place and is enforced on the server, not only by
hiding sidebar links.
"""
from functools import wraps

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.views import redirect_to_login
from django.db.models import Q
from django.shortcuts import render

PLATFORM_OWNER = 'PLATFORM_OWNER'
UNIVERSITY_ADMIN = 'UNIVERSITY_ADMIN'
WARDEN = 'WARDEN'
STUDENT = 'STUDENT'

ROLE_LABELS = {
    PLATFORM_OWNER: 'Platform Owner',
    UNIVERSITY_ADMIN: 'University Admin',
    WARDEN: 'Warden',
    STUDENT: 'Student',
}
ALL_ROLES = (PLATFORM_OWNER, UNIVERSITY_ADMIN, WARDEN, STUDENT)
MANAGEMENT_ROLES = (PLATFORM_OWNER, UNIVERSITY_ADMIN)
STAFF_ROLES = (PLATFORM_OWNER, UNIVERSITY_ADMIN, WARDEN)
# Roles that may be picked on the public registration page.
SELF_REGISTER_ROLES = (STUDENT, WARDEN, UNIVERSITY_ADMIN)

# Login / register tab values. The old 'user' and 'admin' values still work.
TAB_TO_ROLE = {
    'student': STUDENT,
    'user': STUDENT,
    'warden': WARDEN,
    'university_admin': UNIVERSITY_ADMIN,
    'admin': UNIVERSITY_ADMIN,
    'platform_owner': PLATFORM_OWNER,
}
ROLE_TO_TAB = {
    STUDENT: 'student',
    WARDEN: 'warden',
    UNIVERSITY_ADMIN: 'university_admin',
    PLATFORM_OWNER: 'platform_owner',
}
ROLE_DASHBOARD_URL = {
    PLATFORM_OWNER: 'platform_owner_dashboard',
    UNIVERSITY_ADMIN: 'university_admin_dashboard',
    WARDEN: 'warden_dashboard',
    STUDENT: 'student_dashboard',
}

_CACHE_ATTR = '_uniadmin_role_cache'


def role_label(role):
    return ROLE_LABELS.get(role, 'No role')


def _legacy_role(user):
    """Role for an account that has no Profile.role yet (created before roles existed)."""
    from .models import Admin, Student

    if Student.objects.filter(user=user).exists():
        return STUDENT
    if user.is_staff:
        return UNIVERSITY_ADMIN
    admin_match = Q(Name=user.username)
    if user.email:
        admin_match |= Q(Email__iexact=user.email)
    if Admin.objects.filter(admin_match).exists():
        return UNIVERSITY_ADMIN
    return None


def get_user_role(user):
    """Return the user's role constant, or None for anonymous users / accounts with no role."""
    if user is None or not getattr(user, 'is_authenticated', False):
        return None
    if hasattr(user, _CACHE_ATTR):
        return getattr(user, _CACHE_ATTR)

    from .models import Profile

    if user.is_superuser:
        role = PLATFORM_OWNER
    else:
        stored = Profile.objects.filter(user=user).values_list('role', flat=True).first()
        if stored and stored != PLATFORM_OWNER:
            role = stored
        else:
            # A stored PLATFORM_OWNER without is_superuser is not trusted: owners
            # are always superusers (see set_user_role).
            role = _legacy_role(user)
    setattr(user, _CACHE_ATTR, role)
    return role


def clear_role_cache(user):
    if hasattr(user, _CACHE_ATTR):
        delattr(user, _CACHE_ATTR)


def set_user_role(user, role):
    """Store a role on the user's Profile and keep Django's staff/superuser flags in step.

    PLATFORM_OWNER  -> is_superuser and is_staff
    UNIVERSITY_ADMIN -> is_staff (keeps the Django admin site working as before)
    WARDEN, STUDENT -> neither
    """
    from .models import Profile

    if role not in ALL_ROLES:
        raise ValueError(f"Unknown role {role!r}")
    # A new Profile made here belongs to an account created by staff, the CLI or the
    # demo seed, so its email is trusted. Self-registration marks it unverified after.
    profile, _ = Profile.objects.get_or_create(user=user, defaults={'email_verified': True})
    profile.role = role
    profile.save(update_fields=['role'])
    if role != WARDEN:
        profile.assigned_hostels.clear()

    user.is_superuser = role == PLATFORM_OWNER
    user.is_staff = role in MANAGEMENT_ROLES
    user.save(update_fields=['is_superuser', 'is_staff'])
    clear_role_cache(user)
    return profile


def has_role(user, *roles):
    return get_user_role(user) in roles


def is_platform_owner(user):
    return get_user_role(user) == PLATFORM_OWNER


def is_management(user):
    """Platform Owner or University Admin."""
    return get_user_role(user) in MANAGEMENT_ROLES


def is_staff_role(user):
    """Any non-student role: Platform Owner, University Admin or Warden."""
    return get_user_role(user) in STAFF_ROLES


def is_warden(user):
    return get_user_role(user) == WARDEN


# ---------------------------------------------------------------- hostel scoping

def warden_hostel_ids(user):
    """IDs of the hostels a Warden is assigned to (empty list if none)."""
    from .models import Profile

    profile = Profile.objects.filter(user=user).first()
    if profile is None:
        return []
    return list(profile.assigned_hostels.values_list('Hostel_ID', flat=True))


def scope_queryset(user, queryset, hostel_field):
    """Limit a queryset to the Warden's assigned hostels. Other staff roles see everything.

    hostel_field is the lookup path to the Hostel primary key, for example
    'Hostel_ID' on Student, 'Hostel_ID' on Room, 'student__Hostel_ID' on VisitorRequest.
    """
    if get_user_role(user) != WARDEN:
        return queryset
    return queryset.filter(**{f'{hostel_field}__in': warden_hostel_ids(user)})


def can_access_hostel(user, hostel_id):
    if get_user_role(user) != WARDEN:
        return is_staff_role(user)
    return hostel_id in warden_hostel_ids(user)


def can_access_student(user, student):
    """Staff may open a student's records; a Warden only for students in their hostels;
    a student only their own."""
    role = get_user_role(user)
    if role in MANAGEMENT_ROLES:
        return True
    if role == WARDEN:
        return student.Hostel_ID_id in warden_hostel_ids(user)
    if role == STUDENT:
        return student.user_id == user.pk
    return False


# ---------------------------------------------------------------- decorators

def forbidden(request, allowed_roles=None, message=None):
    """Branded 403 page that says which role the page is for."""
    from .utils.audit import log_action

    role = get_user_role(request.user)
    if allowed_roles:
        allowed = ', '.join(role_label(r) for r in allowed_roles)
    else:
        allowed = ''
    if message is None:
        message = (
            f"This page is for {allowed} accounts. "
            f"You are signed in as {role_label(role)}."
            if allowed else "You don't have permission to open this page."
        )
    log_action(request, 'access_denied', details=f"{request.method} {request.path} as {role or 'no role'}")
    dashboard = ROLE_DASHBOARD_URL.get(role)
    return render(request, '403.html', {
        'message': message,
        'dashboard_url_name': dashboard,
        'current_role_label': role_label(role),
    }, status=403)


def role_required(*roles, allow_owner=True):
    """Allow only the given roles. The Platform Owner is admitted everywhere unless
    allow_owner=False (used for student self-service pages that need a Student profile).
    Anonymous users are sent to the login page; other roles get 403."""
    allowed = tuple(roles)
    if allow_owner and PLATFORM_OWNER not in allowed:
        allowed = (PLATFORM_OWNER,) + allowed

    def decorator(view_func):
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path(), settings.LOGIN_URL)
            if get_user_role(request.user) in allowed:
                return view_func(request, *args, **kwargs)
            return forbidden(request, allowed)
        _wrapped.allowed_roles = allowed
        return _wrapped
    return decorator


def staff_member_required(view_func=None, **_ignored):
    """Drop-in replacement for django.contrib.admin's staff_member_required.

    Wardens are not Django staff (they cannot open /admin-panal/), but they do need
    the warden-facing pages that used to check is_staff. The exact roles per page
    are set in urls.py.
    """
    decorator = role_required(*STAFF_ROLES)
    if view_func is None:
        return decorator
    return decorator(view_func)


# Shorthands used in urls.py
owner_only = role_required(PLATFORM_OWNER)
management_only = role_required(*MANAGEMENT_ROLES)
staff_only = role_required(*STAFF_ROLES)
_student_role_only = role_required(STUDENT, allow_owner=False)


def student_only(view_func):
    """Student self-service pages. Besides the Student role these pages need a Student
    profile (hostel, room, fees); an account without one gets a friendly page instead of
    a server error."""
    @wraps(view_func)
    def _needs_profile(request, *args, **kwargs):
        from .models import Student

        if not Student.objects.filter(user=request.user).exists():
            return forbidden(request, (STUDENT,), message=(
                "Your account has the Student role but no student profile yet. "
                "Ask the University Admin to admit you (Students > Add student)."))
        return view_func(request, *args, **kwargs)

    wrapped = _student_role_only(_needs_profile)
    wrapped.allowed_roles = (STUDENT,)
    return wrapped
any_role = role_required(*ALL_ROLES)


def public(view_func):
    """Marks a route as intentionally public (login, register, password reset, Stripe webhook)."""
    view_func.allowed_roles = ('PUBLIC',)
    return view_func


def warn_no_hostels(request):
    """Show a one-line notice to a Warden who has no residence assigned yet."""
    if is_warden(request.user) and not warden_hostel_ids(request.user):
        messages.warning(request, "No residence is assigned to your Warden account yet. "
                                  "Ask a University Admin to assign one on the Manage Wardens page.")

"""Adds the signed-in user's role to every template, so the sidebar can render per role."""
from . import roles


def user_role(request):
    user = getattr(request, 'user', None)
    role = roles.get_user_role(user)
    return {
        'user_role': role,
        'user_role_label': roles.role_label(role) if role else '',
        'is_platform_owner': role == roles.PLATFORM_OWNER,
        'is_university_admin': role == roles.UNIVERSITY_ADMIN,
        'is_warden': role == roles.WARDEN,
        'is_student_role': role == roles.STUDENT,
        'is_management_role': role in roles.MANAGEMENT_ROLES,
        'is_staff_role': role in roles.STAFF_ROLES,
        'role_dashboard_url_name': roles.ROLE_DASHBOARD_URL.get(role, 'login'),
        'user_avatar_url': _avatar_url(user, role),
        'user_profile_url_name': _PROFILE_URLS.get(role, ''),
        'portal_unread_count': _portal_unread(user, role),
    }


def _portal_unread(user, role):
    """Unread header-bell notifications for the signed-in user (0 when signed out)."""
    if not role:
        return 0
    try:
        from .notification_views import unread_count
        return unread_count(user)
    except Exception:  # e.g. before the migration has been applied
        return 0


_PROFILE_URLS = {
    roles.PLATFORM_OWNER: 'platform_owner_profile',
    roles.UNIVERSITY_ADMIN: 'university_admin_profile',
    roles.WARDEN: 'warden_profile',
    roles.STUDENT: 'std_profile',
}


def _avatar_url(user, role):
    """URL of the signed-in user's profile photo, or '' (templates then show the initial).

    Students: Student.profile_picture. Staff (Warden, University Admin, Platform Owner):
    Profile.photo. A file that is missing on disk also returns '' so no broken image shows.
    """
    if not role or not getattr(user, 'is_authenticated', False):
        return ''
    try:
        from .models import Profile, Student
        if role == roles.STUDENT:
            model, field, name = Student, 'profile_picture', Student.objects.filter(user=user).values_list('profile_picture', flat=True).first()
        else:
            model, field, name = Profile, 'photo', Profile.objects.filter(user=user).values_list('photo', flat=True).first()
        if not name:
            return ''
        storage = model._meta.get_field(field).storage
        from django.core.files.storage import FileSystemStorage
        if isinstance(storage, FileSystemStorage) and not storage.exists(name):
            return ''
        return storage.url(name)
    except Exception:  # never let a missing photo break page rendering
        return ''

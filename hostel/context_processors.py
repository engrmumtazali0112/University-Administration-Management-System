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
    }

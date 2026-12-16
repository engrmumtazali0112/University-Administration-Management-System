"""Give every existing account a role, based on what it is today.

superuser -> PLATFORM_OWNER, Student row -> STUDENT,
staff or a matching Admin row -> UNIVERSITY_ADMIN.
Accounts that match nothing are left without a role. Nothing is deleted, and
a role that is already set is never overwritten.
"""
from django.db import migrations


def backfill_roles(apps, schema_editor):
    User = apps.get_model('auth', 'User')
    Profile = apps.get_model('hostel', 'Profile')
    Student = apps.get_model('hostel', 'Student')
    Admin = apps.get_model('hostel', 'Admin')

    student_user_ids = set(Student.objects.exclude(user=None).values_list('user_id', flat=True))
    admin_emails = {e.lower() for e in Admin.objects.exclude(Email='').values_list('Email', flat=True) if e}
    admin_names = set(Admin.objects.values_list('Name', flat=True))

    for user in User.objects.all():
        profile, _ = Profile.objects.get_or_create(user=user)
        if profile.role:
            continue
        if user.is_superuser:
            role = 'PLATFORM_OWNER'
        elif user.pk in student_user_ids:
            role = 'STUDENT'
        elif user.is_staff or (user.email and user.email.lower() in admin_emails) or user.username in admin_names:
            role = 'UNIVERSITY_ADMIN'
        else:
            continue
        profile.role = role
        profile.save(update_fields=['role'])


class Migration(migrations.Migration):

    dependencies = [
        ('hostel', '0098_roles_audit_notifications'),
    ]

    operations = [
        migrations.RunPython(backfill_roles, migrations.RunPython.noop),
    ]

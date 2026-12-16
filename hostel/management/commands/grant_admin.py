"""
Inspect or fix an account's admin role without deleting any data.

    python manage.py grant_admin <username> --check
    python manage.py grant_admin <username> [--email someone@example.com]

The fix marks the Django user as staff, optionally updates its email, and makes
sure an Admin record linked by that email exists. It never changes the password:
use `python manage.py changepassword <username>` for that.
"""
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q

from hostel import roles
from hostel.models import Admin, Student


class Command(BaseCommand):
    help = "Show or grant the Admin role for an existing user (no data is deleted)."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("--email", help="Set this email on the user and its Admin record.")
        parser.add_argument("--check", action="store_true", help="Only show the account's current role data.")

    def _linked_admins(self, user):
        match = Q(Name=user.username)
        if user.email:
            match |= Q(Email__iexact=user.email)
        return Admin.objects.filter(match)

    def _report(self, user):
        admins = self._linked_admins(user)
        self.stdout.write(f"User:         {user.username} (id {user.pk})")
        self.stdout.write(f"Email:        {user.email or '(empty)'}")
        self.stdout.write(f"is_active:    {user.is_active}")
        self.stdout.write(f"is_staff:     {user.is_staff}")
        self.stdout.write(f"is_superuser: {user.is_superuser}")
        self.stdout.write(f"Student row:  {Student.objects.filter(user=user).exists()}")
        self.stdout.write(f"UniAdmin role: {roles.role_label(roles.get_user_role(user))}")
        if admins.exists():
            for a in admins:
                self.stdout.write(f"Admin row:    id {a.Admin_ID}, Name='{a.Name}', Email='{a.Email}', Role='{a.Admin_Role}'")
        else:
            self.stdout.write("Admin row:    none linked by username or email")
        other = Admin.objects.exclude(pk__in=admins.values("pk"))
        if other.exists():
            self.stdout.write("Other Admin rows in the database:")
            for a in other:
                self.stdout.write(f"    id {a.Admin_ID}, Name='{a.Name}', Email='{a.Email}'")

    def handle(self, *args, **opts):
        try:
            user = User.objects.get(username=opts["username"])
        except User.DoesNotExist:
            raise CommandError(f"No user with username '{opts['username']}'.")

        if opts["check"]:
            self._report(user)
            return

        with transaction.atomic():
            if opts["email"]:
                user.email = opts["email"]
            user.is_staff = True
            user.is_active = True
            user.save(update_fields=["email", "is_staff", "is_active"])

            admin = self._linked_admins(user).first()
            if admin is None:
                admin = Admin.objects.create(
                    Name=user.get_full_name() or user.username,
                    Email=user.email,
                    Password=user.password,  # hash only, never the plain password
                    Contact_Information=user.email,
                    Admin_Role="Staff",
                )
                self.stdout.write(self.style.SUCCESS(f"Created Admin record id {admin.Admin_ID}."))
            elif user.email and (admin.Email or "").lower() != user.email.lower():
                admin.Email = user.email
                admin.save(update_fields=["Email"])
                self.stdout.write(self.style.SUCCESS(f"Updated email on Admin record id {admin.Admin_ID}."))

            if not user.is_superuser:  # never demote a Platform Owner
                roles.set_user_role(user, roles.UNIVERSITY_ADMIN)

        self.stdout.write(self.style.SUCCESS(f"'{user.username}' now has the University Admin role."))
        if Student.objects.filter(user=user).exists():
            self.stdout.write(self.style.WARNING("Note: this user also has a Student profile. It now signs in on the University Admin tab only."))
        self._report(user)

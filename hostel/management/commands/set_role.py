"""
Show or set an account's UniAdmin role. This is how a Platform Owner is created:
the registration page never offers that role.

    python manage.py set_role <username> --check
    python manage.py set_role <username> PLATFORM_OWNER
    python manage.py set_role <username> UNIVERSITY_ADMIN
    python manage.py set_role <username> WARDEN --hostel "Hostel A" --hostel "Hostel B"
    python manage.py set_role <username> STUDENT      (needs an existing Student record)

    python manage.py set_role --list                    every account and its role

Nothing is deleted. PLATFORM_OWNER also sets is_superuser/is_staff, UNIVERSITY_ADMIN
sets is_staff, WARDEN and STUDENT clear both.
"""
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from hostel import roles
from hostel.models import Hostel, Profile, Student
from hostel.utils.audit import log_action


class Command(BaseCommand):
    help = "Show or set the UniAdmin role (PLATFORM_OWNER, UNIVERSITY_ADMIN, WARDEN, STUDENT) of an account."

    def add_arguments(self, parser):
        parser.add_argument("username", nargs="?")
        parser.add_argument("role", nargs="?", choices=roles.ALL_ROLES)
        parser.add_argument("--check", action="store_true", help="Only show the account's role.")
        parser.add_argument("--list", action="store_true", help="List every account with its role.")
        parser.add_argument("--hostel", action="append", default=[],
                            help="Hostel name to assign to a Warden (repeatable). Replaces existing assignments.")
        parser.add_argument("--email", help="Also set this email on the account.")

    def _show(self, user):
        role = roles.get_user_role(user)
        hostels = []
        profile = Profile.objects.filter(user=user).first()
        if profile:
            hostels = list(profile.assigned_hostels.values_list("Hostel_Name", flat=True))
        self.stdout.write(f"{user.username:<24} {roles.role_label(role):<18} active={user.is_active} "
                          f"staff={user.is_staff} superuser={user.is_superuser}"
                          + (f" hostels={', '.join(hostels)}" if hostels else ""))

    def handle(self, *args, **opts):
        if opts["list"]:
            for user in User.objects.order_by("username"):
                self._show(user)
            return

        if not opts["username"]:
            raise CommandError("Give a username, or use --list.")
        try:
            user = User.objects.get(username=opts["username"])
        except User.DoesNotExist:
            raise CommandError(f"No user with username '{opts['username']}'. "
                               f"Create one first with `python manage.py createsuperuser` (for an owner) or the register page.")

        if opts["check"] or not opts["role"]:
            self._show(user)
            return

        role = opts["role"]
        if role == roles.STUDENT and not Student.objects.filter(user=user).exists():
            raise CommandError("This account has no Student record. Admit it from Students > Add Student instead.")

        hostels = []
        if opts["hostel"]:
            if role != roles.WARDEN:
                raise CommandError("--hostel only applies to the WARDEN role.")
            for name in opts["hostel"]:
                hostel = Hostel.objects.filter(Hostel_Name__iexact=name).first()
                if hostel is None:
                    raise CommandError(f"No hostel named '{name}'.")
                hostels.append(hostel)

        old_role = roles.get_user_role(user)
        with transaction.atomic():
            if opts["email"]:
                user.email = opts["email"]
                user.save(update_fields=["email"])
            profile = roles.set_user_role(user, role)
            if hostels:
                profile.assigned_hostels.set(hostels)
            log_action(None, "role_change", target_user=user,
                       details=f"{roles.role_label(old_role)} -> {roles.role_label(role)} (management command)")

        self.stdout.write(self.style.SUCCESS(f"'{user.username}' is now {roles.role_label(role)}."))
        self._show(user)

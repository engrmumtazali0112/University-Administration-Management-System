"""
Role-based access control and email notification tests.

Run with:  python manage.py test hostel
They use a throwaway test database; your db.sqlite3 is never touched.
"""
from datetime import timedelta

from django.contrib.auth.models import User
from django.core import mail
from django.utils import timezone
from django.test import TestCase, override_settings
from django.urls import URLPattern, get_resolver, reverse

from hostel import roles
from hostel.models import (
    Admin, AuditLog, Complaint, Hostel, MessMembership, NotificationLog, Profile, Room, Student,
    Visitor, VisitorRequest,
)

PASSWORD = 'Str0ng-pass-123'


def make_hostel(name):
    return Hostel.objects.create(Hostel_Name=name, No_Of_Students=300, No_Of_Rooms=1, One_Seater_Rooms=1)


def make_user(username, role, email=None, **extra):
    user = User.objects.create_user(username=username, password=PASSWORD,
                                    email=email or f'{username}@example.com', **extra)
    if role:
        roles.set_user_role(user, role)
    return user


def make_student(username, hostel, room, reg):
    user = User.objects.create_user(username=username, password=PASSWORD, email=f'{username}@example.com',
                                    first_name=username.title())
    student = Student.objects.create(
        user=user, F_Name=username.title(), L_Name='Test', Registration_Number=reg, Contact_Info='0300',
        Address='Campus', Department='CS', FatherName='Father', Hostel_ID=hostel, Room_ID=room,
    )
    roles.set_user_role(user, roles.STUDENT)
    return student


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
                   PLATFORM_OWNER_EMAIL='owner-alerts@example.com',
                   STAFF_SIGNUP_REQUIRES_APPROVAL=False)
class RoleTestBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.hostel_a = make_hostel('Hostel A')
        cls.hostel_b = make_hostel('Hostel B')
        cls.room_a = Room.objects.create(Room_Type='One Seater', Capacity=1, Location='A', Room_No='A-1',
                                         Floor_No=1, Hostel_ID=cls.hostel_a)
        cls.room_b = Room.objects.create(Room_Type='One Seater', Capacity=1, Location='B', Room_No='B-1',
                                         Floor_No=1, Hostel_ID=cls.hostel_b)
        cls.owner = make_user('owner', roles.PLATFORM_OWNER)
        cls.uni_admin = make_user('uniadmin', roles.UNIVERSITY_ADMIN)
        Admin.objects.create(Name='uniadmin', Email='uniadmin@example.com', Contact_Information='x',
                             Admin_Role='University Admin')
        cls.warden = make_user('warden', roles.WARDEN)
        Profile.objects.get(user=cls.warden).assigned_hostels.add(cls.hostel_a)
        cls.student_a = make_student('alice', cls.hostel_a, cls.room_a, 'REG-A')
        cls.student_b = make_student('bob', cls.hostel_b, cls.room_b, 'REG-B')

    def login_as(self, user):
        self.client.force_login(user)


class RoleResolutionTests(RoleTestBase):
    def test_roles_are_resolved(self):
        self.assertEqual(roles.get_user_role(User.objects.get(pk=self.owner.pk)), roles.PLATFORM_OWNER)
        self.assertEqual(roles.get_user_role(User.objects.get(pk=self.uni_admin.pk)), roles.UNIVERSITY_ADMIN)
        self.assertEqual(roles.get_user_role(User.objects.get(pk=self.warden.pk)), roles.WARDEN)
        self.assertEqual(roles.get_user_role(User.objects.get(pk=self.student_a.user.pk)), roles.STUDENT)

    def test_django_flags_follow_role(self):
        self.assertTrue(self.owner.is_superuser and self.owner.is_staff)
        self.assertTrue(self.uni_admin.is_staff and not self.uni_admin.is_superuser)
        self.assertFalse(self.warden.is_staff or self.warden.is_superuser)

    def test_legacy_account_without_profile_role(self):
        legacy_staff = User.objects.create_user('legacy', password=PASSWORD, is_staff=True)
        self.assertEqual(roles.get_user_role(legacy_staff), roles.UNIVERSITY_ADMIN)

    def test_stored_owner_role_without_superuser_is_not_trusted(self):
        user = make_user('fake_owner', roles.WARDEN)
        Profile.objects.filter(user=user).update(role=roles.PLATFORM_OWNER)
        self.assertNotEqual(roles.get_user_role(User.objects.get(pk=user.pk)), roles.PLATFORM_OWNER)


class LoginTests(RoleTestBase):
    def post_login(self, username, tab):
        return self.client.post(reverse('login'), {'username': username, 'password': PASSWORD, 'login_type': tab})

    def test_each_role_lands_on_its_dashboard(self):
        cases = [
            ('owner', 'platform_owner', 'platform_owner_dashboard'),
            ('uniadmin', 'university_admin', 'university_admin_dashboard'),
            ('warden', 'warden', 'warden_dashboard'),
            ('alice', 'student', 'student_dashboard'),
        ]
        for username, tab, url_name in cases:
            with self.subTest(username=username):
                response = self.post_login(username, tab)
                self.assertRedirects(response, reverse(url_name), fetch_redirect_response=False)
                self.assertEqual(self.client.get(reverse(url_name)).status_code, 200)
                self.client.logout()

    def test_wrong_tab_gives_precise_message(self):
        response = self.post_login('warden', 'student')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'This account is registered as Warden. Please select the Warden tab.')
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertTrue(AuditLog.objects.filter(action='login_wrong_role').exists())

    def test_student_on_admin_tab(self):
        response = self.post_login('alice', 'university_admin')
        self.assertContains(response, 'This account is registered as Student. Please select the Student tab.')

    def test_old_tab_values_still_work(self):
        self.assertRedirects(self.post_login('alice', 'user'), reverse('student_dashboard'), fetch_redirect_response=False)
        self.client.logout()
        self.assertRedirects(self.post_login('uniadmin', 'admin'), reverse('university_admin_dashboard'),
                             fetch_redirect_response=False)

    def test_bad_password(self):
        response = self.client.post(reverse('login'), {'username': 'alice', 'password': 'nope', 'login_type': 'student'})
        self.assertContains(response, 'Invalid username or password.')

    def test_dashboard_url_sends_user_to_own_dashboard(self):
        self.login_as(self.warden)
        self.assertRedirects(self.client.get(reverse('dashboard')), reverse('warden_dashboard'))

    def test_login_page_shows_four_roles(self):
        response = self.client.get(reverse('login'))
        for label in ('Student', 'Warden', 'University Admin', 'Platform Owner', 'Authorized only'):
            self.assertContains(response, label)


class AccessMatrixTests(RoleTestBase):
    def assertStatus(self, user, url, expected):
        self.client.force_login(user)
        response = self.client.get(url)
        self.assertEqual(response.status_code, expected, f"{user.username} GET {url}")
        self.client.logout()

    def test_anonymous_is_sent_to_login(self):
        for name in ('list_students', 'platform_owner_dashboard', 'student_dashboard', 'warden_dashboard'):
            response = self.client.get(reverse(name))
            self.assertEqual(response.status_code, 302)
            self.assertTrue(response['Location'].startswith(reverse('login')))

    def test_student_cannot_open_staff_pages(self):
        for name in ('list_students', 'list_hostels', 'list_rooms', 'add_student', 'fee_management',
                     'platform_owner_dashboard', 'platform_owner_users', 'university_admin_dashboard',
                     'warden_dashboard', 'manage_wardens', 'list_complaints', 'admin_manage_visitor_requests',
                     'mess_request', 'admin_payment_requests', 'export_students_csv'):
            with self.subTest(name=name):
                self.assertStatus(self.student_a.user, reverse(name), 403)
        self.assertStatus(self.student_a.user, reverse('view_student', args=[self.student_b.pk]), 403)
        self.assertStatus(self.student_a.user, reverse('delete_student', args=[self.student_b.pk]), 403)

    def test_warden_limits(self):
        for name in ('platform_owner_dashboard', 'platform_owner_users', 'university_admin_dashboard',
                     'manage_wardens', 'fee_management', 'add_hostel', 'add_student', 'admin_payment_requests',
                     'student_dashboard', 'export_students_csv'):
            with self.subTest(name=name):
                self.assertStatus(self.warden, reverse(name), 403)
        self.assertStatus(self.warden, reverse('edit_room', args=[self.room_a.pk]), 403)
        self.assertStatus(self.warden, reverse('delete_hostel', args=[self.hostel_a.pk]), 403)
        for name in ('warden_dashboard', 'list_students', 'list_complaints', 'admin_manage_visitor_requests',
                     'mess_request', 'admin_showcase_notices'):
            with self.subTest(name=name):
                self.assertStatus(self.warden, reverse(name), 200)

    def test_warden_only_sees_assigned_hostel(self):
        self.assertStatus(self.warden, reverse('view_student', args=[self.student_a.pk]), 200)
        self.assertStatus(self.warden, reverse('view_student', args=[self.student_b.pk]), 403)
        self.assertStatus(self.warden, reverse('view_hostel_rooms', args=[self.hostel_b.pk]), 403)
        self.client.force_login(self.warden)
        response = self.client.get(reverse('list_students'))
        self.assertContains(response, 'REG-A')
        self.assertNotContains(response, 'REG-B')

    def test_university_admin_limits(self):
        for name in ('platform_owner_dashboard', 'platform_owner_users', 'platform_owner_audit_log', 'warden_dashboard'):
            with self.subTest(name=name):
                self.assertStatus(self.uni_admin, reverse(name), 403)
        self.assertStatus(self.uni_admin, reverse('delete_student', args=[self.student_b.pk]), 403)
        self.assertStatus(self.uni_admin, reverse('platform_owner_export', args=['users']), 403)
        for name in ('university_admin_dashboard', 'manage_wardens', 'fee_management', 'list_students', 'add_student'):
            with self.subTest(name=name):
                self.assertStatus(self.uni_admin, reverse(name), 200)

    def test_owner_can_open_everything_staff_side(self):
        for name in ('platform_owner_dashboard', 'platform_owner_users', 'platform_owner_audit_log',
                     'university_admin_dashboard', 'manage_wardens', 'fee_management', 'list_students',
                     'list_hostels', 'list_complaints', 'admin_manage_visitor_requests', 'mess_request'):
            with self.subTest(name=name):
                self.assertStatus(self.owner, reverse(name), 200)
        self.assertStatus(self.owner, reverse('view_student', args=[self.student_b.pk]), 200)
        self.assertStatus(self.owner, reverse('platform_owner_export', args=['audit']), 200)

    def test_denied_access_is_audited(self):
        self.assertStatus(self.student_a.user, reverse('platform_owner_dashboard'), 403)
        self.assertTrue(AuditLog.objects.filter(action='access_denied', actor=self.student_a.user).exists())

    def test_every_route_declares_its_roles(self):
        """No URL in the hostel app may be left without a role decorator (or an explicit public marker)."""
        resolver = get_resolver()
        missing = []

        def walk(patterns, prefix=''):
            for p in patterns:
                if isinstance(p, URLPattern):
                    if p.callback.__module__.split('.')[0] == 'hostel' and not hasattr(p.callback, 'allowed_roles'):
                        missing.append(prefix + str(p.pattern))
                else:
                    walk(p.url_patterns, prefix + str(p.pattern))
        walk(resolver.url_patterns)
        self.assertEqual(missing, [])


class OwnerUserManagementTests(RoleTestBase):
    def test_owner_changes_role_and_emails_are_sent(self):
        self.client.force_login(self.owner)
        target = make_user('newstaff', roles.WARDEN)
        mail.outbox.clear()
        response = self.client.post(reverse('platform_owner_users'),
                                    {'user_id': target.pk, 'action': 'change_role', 'role': roles.UNIVERSITY_ADMIN})
        self.assertEqual(response.status_code, 302)
        target.refresh_from_db()
        self.assertEqual(roles.get_user_role(target), roles.UNIVERSITY_ADMIN)
        self.assertTrue(target.is_staff)
        recipients = [addr for m in mail.outbox for addr in m.to]
        self.assertIn('owner-alerts@example.com', recipients)
        self.assertIn('newstaff@example.com', recipients)
        self.assertTrue(AuditLog.objects.filter(action='role_change', target_user=target).exists())

    def test_owner_cannot_change_own_role(self):
        self.client.force_login(self.owner)
        self.client.post(reverse('platform_owner_users'),
                         {'user_id': self.owner.pk, 'action': 'change_role', 'role': roles.STUDENT})
        self.assertEqual(roles.get_user_role(User.objects.get(pk=self.owner.pk)), roles.PLATFORM_OWNER)

    def test_university_admin_assigns_warden_hostels(self):
        self.client.force_login(self.uni_admin)
        self.client.post(reverse('manage_wardens'), {'user_id': self.warden.pk, 'action': 'assign',
                                                     'hostels': [self.hostel_b.pk]})
        self.assertEqual(roles.warden_hostel_ids(self.warden), [self.hostel_b.pk])

    def test_university_admin_cannot_touch_non_wardens_on_warden_page(self):
        self.client.force_login(self.uni_admin)
        response = self.client.post(reverse('manage_wardens'), {'user_id': self.owner.pk, 'action': 'deactivate'})
        self.assertEqual(response.status_code, 404)
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.is_active)


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
                   PLATFORM_OWNER_EMAIL='owner-alerts@example.com')
class RegistrationTests(TestCase):
    def register(self, tab, username, **extra):
        data = {'registration_type': tab, 'name': f'{username.title()} User', 'email': f'{username}@example.com',
                'username': username, 'password': PASSWORD, 'confirm_password': PASSWORD}
        data.update(extra)
        return self.client.post(reverse('register'), data)

    def test_warden_self_registration(self):
        response = self.register('warden', 'wendy')
        self.assertEqual(response.status_code, 302)
        user = User.objects.get(username='wendy')
        self.assertEqual(roles.get_user_role(user), roles.WARDEN)
        self.assertFalse(user.is_staff)
        recipients = [addr for m in mail.outbox for addr in m.to]
        self.assertIn('wendy@example.com', recipients)            # verification link
        self.assertIn('owner-alerts@example.com', recipients)     # owner alert
        self.assertEqual(NotificationLog.objects.filter(event__in=['email_verification', 'new_registration']).count(), 2)

    def test_university_admin_self_registration(self):
        self.register('university_admin', 'uma')
        user = User.objects.get(username='uma')
        self.assertEqual(roles.get_user_role(user), roles.UNIVERSITY_ADMIN)
        self.assertTrue(user.is_staff)

    def test_student_self_registration(self):
        self.register('student', 'sam', registration_number='REG-S')
        user = User.objects.get(username='sam')
        self.assertEqual(roles.get_user_role(user), roles.STUDENT)
        self.assertTrue(Student.objects.filter(user=user, Registration_Number='REG-S').exists())

    def test_platform_owner_cannot_self_register(self):
        response = self.register('platform_owner', 'mallory')
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(username='mallory').exists())
        self.assertContains(response, "Platform Owner accounts can")

    @override_settings(STAFF_SIGNUP_REQUIRES_APPROVAL=True)
    def test_staff_signup_approval_setting(self):
        self.register('warden', 'pending_w')
        self.assertFalse(User.objects.get(username='pending_w').is_active)
        response = self.client.post(reverse('login'), {'username': 'pending_w', 'password': PASSWORD,
                                                       'login_type': 'warden'})
        self.assertContains(response, 'verify your email')   # verification comes first
        self.verify_latest_link()
        response = self.client.post(reverse('login'), {'username': 'pending_w', 'password': PASSWORD,
                                                       'login_type': 'warden'})
        self.assertContains(response, 'not active yet')         # then approval

    def verify_latest_link(self):
        import re
        body = [m for m in mail.outbox if m.subject.endswith('Verify your email address')][-1].body
        path = re.search(r'https?://[^/]+(/hostel/verify-email/[^\s]+/)', body).group(1)
        return self.client.get(path)


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
                   PLATFORM_OWNER_EMAIL='owner-alerts@example.com',
                   STAFF_SIGNUP_REQUIRES_APPROVAL=False,
                   EMAIL_VERIFICATION_REQUIRED=True)
class EmailVerificationTests(TestCase):
    def register(self, tab='student', username='sam', **extra):
        data = {'registration_type': tab, 'name': f'{username.title()} User', 'email': f'{username}@gmail.com',
                'username': username, 'password': PASSWORD, 'confirm_password': PASSWORD,
                'registration_number': f'REG-{username}'}
        data.update(extra)
        return self.client.post(reverse('register'), data)

    def login(self, username='sam', tab='student'):
        return self.client.post(reverse('login'), {'username': username, 'password': PASSWORD, 'login_type': tab})

    def link_path(self):
        import re
        body = [m for m in mail.outbox if m.subject.endswith('Verify your email address')][-1].body
        return re.search(r'https?://[^/]+(/hostel/verify-email/[^\s]+/)', body).group(1)

    def test_register_sends_link_and_shows_inbox_page(self):
        response = self.register()
        self.assertRedirects(response, reverse('verification_sent'))
        self.assertEqual(mail.outbox[0].to, ['sam@gmail.com'])
        self.assertIn('/hostel/verify-email/', mail.outbox[0].body)
        page = self.client.get(reverse('verification_sent'))
        self.assertContains(page, 'Check your Gmail inbox')
        self.assertContains(page, 'sa***@gmail.com')
        self.assertFalse(Profile.objects.get(user__username='sam').email_verified)

    def test_unverified_login_blocked_then_verified_login_works(self):
        self.register()
        response = self.login()
        self.assertContains(response, 'Please verify your email before signing in.')
        self.assertContains(response, 'Resend verification email')
        self.assertNotIn('_auth_user_id', self.client.session)

        response = self.client.get(self.link_path())
        self.assertRedirects(response, f"{reverse('login')}?role=student", fetch_redirect_response=False)
        profile = Profile.objects.get(user__username='sam')
        self.assertTrue(profile.email_verified)
        self.assertIsNotNone(profile.email_verified_at)
        self.assertTrue(NotificationLog.objects.filter(event='welcome', related_user=profile.user).exists())
        self.assertTrue(AuditLog.objects.filter(action='email_verified').exists())

        self.assertRedirects(self.login(), reverse('student_dashboard'), fetch_redirect_response=False)

    def test_each_self_register_role_must_verify(self):
        for tab, name in (('warden', 'wally'), ('university_admin', 'ulla')):
            with self.subTest(tab=tab):
                self.register(tab, name)
                self.assertContains(self.login(name, tab), 'Please verify your email')
                self.client.get(self.link_path())
                self.assertEqual(self.login(name, tab).status_code, 302)
                self.client.logout()

    def test_link_is_single_use_and_tampering_fails(self):
        self.register()
        path = self.link_path()
        self.client.get(path)
        again = self.client.get(path)  # already verified -> friendly redirect, not an error
        self.assertEqual(again.status_code, 302)
        bad = self.client.get(path[:-3] + 'xx/')
        self.assertIn(bad.status_code, (302, 400))

    def test_invalid_token_shows_error_with_resend(self):
        self.register()
        user = User.objects.get(username='sam')
        from django.utils.encoding import force_bytes
        from django.utils.http import urlsafe_base64_encode
        uid = urlsafe_base64_encode(force_bytes(user.pk))
        response = self.client.get(reverse('verify_email', args=[uid, 'abc-123']))
        self.assertEqual(response.status_code, 400)
        self.assertContains(response, 'Link invalid or expired', status_code=400)
        self.assertContains(response, 'Resend verification email', status_code=400)

    def test_expired_link_is_rejected(self):
        self.register()
        path = self.link_path()
        with override_settings(EMAIL_VERIFICATION_TIMEOUT=-1):
            response = self.client.get(path)
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Profile.objects.get(user__username='sam').email_verified)

    def test_password_reset_token_is_not_a_verification_token(self):
        from django.contrib.auth.tokens import default_token_generator
        from django.utils.encoding import force_bytes
        from django.utils.http import urlsafe_base64_encode
        self.register()
        user = User.objects.get(username='sam')
        uid = urlsafe_base64_encode(force_bytes(user.pk))
        response = self.client.get(reverse('verify_email', args=[uid, default_token_generator.make_token(user)]))
        self.assertEqual(response.status_code, 400)

    def test_resend_has_cooldown_and_new_link_replaces_old(self):
        self.register()
        old_path = self.link_path()
        sent = len(mail.outbox)
        self.client.post(reverse('resend_verification'))          # within cooldown
        self.assertEqual(len(mail.outbox), sent)
        Profile.objects.filter(user__username='sam').update(
            verification_sent_at=timezone.now() - timedelta(minutes=5))
        self.client.post(reverse('resend_verification'))
        self.assertEqual(len(mail.outbox), sent + 1)
        self.assertEqual(self.client.get(old_path).status_code, 400)   # old link no longer valid
        self.assertEqual(self.client.get(self.link_path()).status_code, 302)

    def test_resend_by_email_does_not_reveal_accounts(self):
        response = self.client.post(reverse('resend_verification'), {'email': 'nobody@gmail.com'}, follow=True)
        self.assertContains(response, 'If an unverified account uses that address')
        self.assertEqual(len(mail.outbox), 0)

    def test_resend_from_login_page_after_block(self):
        self.register()
        Profile.objects.filter(user__username='sam').update(
            verification_sent_at=timezone.now() - timedelta(minutes=5))
        self.client = self.client_class()           # fresh session, like a later visit
        self.login()
        sent = len(mail.outbox)
        self.client.post(reverse('resend_verification'))
        self.assertEqual(len(mail.outbox), sent + 1)

    def test_superuser_and_staff_created_accounts_are_not_blocked(self):
        owner = User.objects.create_superuser('boss', 'boss@example.com', PASSWORD)
        Profile.objects.update_or_create(user=owner, defaults={'email_verified': False})
        self.assertEqual(self.login('boss', 'platform_owner').status_code, 302)
        self.client.logout()
        warden = make_user('staffmade', roles.WARDEN)
        self.assertTrue(Profile.objects.get(user=warden).email_verified)
        self.assertEqual(self.login('staffmade', 'warden').status_code, 302)

    @override_settings(EMAIL_VERIFICATION_REQUIRED=False)
    def test_feature_can_be_switched_off(self):
        response = self.register()
        self.assertRedirects(response, f"{reverse('login')}?role=student", fetch_redirect_response=False)
        self.assertEqual(self.login().status_code, 302)


def _future(days, hour):
    """datetime-local string `days` from now at `hour`:00 (keeps tests valid as time passes)."""
    from datetime import timedelta
    from django.utils import timezone
    return (timezone.localtime() + timedelta(days=days)).replace(hour=hour, minute=0).strftime('%Y-%m-%dT%H:%M')


class NotificationTriggerTests(RoleTestBase):
    def test_complaint_emails_assigned_warden(self):
        self.client.force_login(self.student_a.user)
        mail.outbox.clear()
        self.client.post(reverse('submit_complaint'), {'complaint_description': 'Fan broken', 'complaint_type': 'Maintenance'})
        self.assertTrue(Complaint.objects.filter(Student_ID=self.student_a).exists())
        self.assertIn('warden@example.com', [a for m in mail.outbox for a in m.to])

    def test_visitor_request_and_decision(self):
        self.client.force_login(self.student_a.user)
        mail.outbox.clear()
        self.client.post(reverse('request_visitor'), {
            'visitor_name': 'Uncle', 'contact_info': '0300-1234567', 'cnic': '12345-1234567-1',
            'purpose_of_visit': 'Family visit', 'time_in': _future(1, 10), 'time_out': _future(1, 12)})
        vr = VisitorRequest.objects.get(student=self.student_a)
        self.assertEqual(vr.status, 'PENDING')
        self.assertIn('warden@example.com', [a for m in mail.outbox for a in m.to])

        mail.outbox.clear()
        self.client.force_login(self.warden)
        self.client.post(reverse('admin_manage_visitor_requests'), {'request_id': vr.pk, 'status': 'APPROVED'})
        vr.refresh_from_db()
        self.assertEqual(vr.status, 'APPROVED')
        self.assertIn('alice@example.com', [a for m in mail.outbox for a in m.to])

    def test_warden_cannot_decide_other_hostel_visitors(self):
        visitor = Visitor.objects.create(name='X', contact_info='1', student=self.student_b,
                                         Visitor_ID_Proof='1', purpose_of_visit='p')
        vr = VisitorRequest.objects.create(student=self.student_b, visitor=visitor)
        self.client.force_login(self.warden)
        self.client.post(reverse('admin_manage_visitor_requests'), {'request_id': vr.pk, 'status': 'APPROVED'})
        vr.refresh_from_db()
        self.assertEqual(vr.status, 'PENDING')
        self.assertEqual(self.client.post(reverse('update_visitor_request', args=[vr.pk]),
                                          {'status': 'APPROVED'}).status_code, 403)

    def test_mess_decision_emails_student(self):
        from datetime import date
        membership = MessMembership.objects.create(student=self.student_a, start_date=date.today(),
                                                   end_date=date.today(), status='Pending')
        self.client.force_login(self.warden)
        mail.outbox.clear()
        self.client.post(reverse('mess_request'), {'request_id': membership.pk, 'action': 'approve'})
        membership.refresh_from_db()
        self.assertTrue(membership.approved)
        self.assertIn('alice@example.com', [a for m in mail.outbox for a in m.to])

    def test_password_reset_goes_through_email_utility(self):
        mail.outbox.clear()
        self.client.post(reverse('password_reset'), {'email': 'alice@example.com'})
        self.assertEqual(len(mail.outbox), 1)
        self.assertTrue(NotificationLog.objects.filter(event='password_reset', status='SENT').exists())

    def test_fee_payment_emails(self):
        from hostel.utils import email as notify
        mail.outbox.clear()
        with self.settings(LARGE_PAYMENT_THRESHOLD=1000):
            notify.notify_fee_payment(self.student_a, 5000, receipt_number='R-1', semester='Fall-2026')
        recipients = [a for m in mail.outbox for a in m.to]
        self.assertIn('alice@example.com', recipients)          # student confirmation
        self.assertIn('uniadmin@example.com', recipients)       # university admin
        self.assertIn('owner-alerts@example.com', recipients)   # large payment

    def test_email_failure_is_logged_not_raised(self):
        from hostel.utils import email as notify
        with self.settings(EMAIL_BACKEND='hostel.tests.BrokenBackend'):
            ok = notify.send_notification('test', 'Subject', 'Body', ['x@example.com'])
        self.assertFalse(ok)
        self.assertTrue(NotificationLog.objects.filter(event='test', status='FAILED').exists())


class BrokenBackend:
    def __init__(self, *args, **kwargs):
        pass

    def send_messages(self, messages):
        raise OSError('SMTP down')


# ---------------------------------------------------------------- Student profile
import io
import shutil
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile

_PROFILE_MEDIA = tempfile.mkdtemp(prefix='uniadmin-test-media-')


def _png_upload(name='me.png', fmt='PNG', content_type='image/png'):
    from PIL import Image
    buf = io.BytesIO()
    Image.new('RGB', (40, 40), (37, 99, 235)).save(buf, fmt)
    return SimpleUploadedFile(name, buf.getvalue(), content_type=content_type)


@override_settings(MEDIA_ROOT=_PROFILE_MEDIA)
class StudentProfileEditTests(RoleTestBase):
    """The student's own profile page is editable; photo upload and email validation work."""

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(_PROFILE_MEDIA, ignore_errors=True)

    def setUp(self):
        self.login_as(self.student_a.user)
        self.url = reverse('std_profile')

    def payload(self, **changes):
        data = {'first_name': 'Mumtaz', 'last_name': 'Ali', 'father_name': 'Farooq Shah',
                'email': 'mumtaz@example.com', 'contact_info': '0347-6338292',
                'department': 'Computer Science', 'address': 'Village Mian Khan, Mardan'}
        data.update(changes)
        return data

    def test_page_renders_editable_multipart_form(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'enctype="multipart/form-data"')
        self.assertContains(response, 'name="email"')
        self.assertContains(response, 'Save changes')

    def test_valid_save_updates_user_and_student(self):
        response = self.client.post(self.url, self.payload(profile_picture=_png_upload()), follow=True)
        self.assertRedirects(response, self.url)
        student = Student.objects.select_related('user').get(pk=self.student_a.pk)
        self.assertEqual((student.F_Name, student.L_Name, student.Department), ('Mumtaz', 'Ali', 'Computer Science'))
        self.assertEqual(student.user.email, 'mumtaz@example.com')
        self.assertEqual((student.user.first_name, student.user.last_name), ('Mumtaz', 'Ali'))
        self.assertEqual(student.Contact_Info, '0347-6338292')
        self.assertTrue(student.profile_picture.name.startswith('student_profiles/student_'))
        self.assertContains(response, student.profile_picture.url)          # banner
        self.assertContains(response, 'sb-avatar has-photo')                # sidebar
        self.assertContains(response, 'updated successfully')

    def test_malformed_email_is_rejected(self):
        for bad in ('mumtaz@gmail', 'mumtaz@@gmail.com', 'mumtaz@gmail..com', 'mum taz@gmail.com', 'mumtaz.@gmail.com'):
            response = self.client.post(self.url, self.payload(email=bad))
            self.assertEqual(response.status_code, 200, bad)
            self.assertContains(response, 'Enter a valid email address')
        self.assertEqual(User.objects.get(pk=self.student_a.user.pk).email, 'alice@example.com')

    def test_wellformed_typo_domain_is_accepted_with_hint(self):
        response = self.client.post(self.url, self.payload(email='mumtaz@gnmail.com'), follow=True)
        self.assertRedirects(response, self.url)
        self.assertEqual(User.objects.get(pk=self.student_a.user.pk).email, 'mumtaz@gnmail.com')
        self.assertContains(response, 'Did you mean @gmail.com')

    def test_email_must_be_unique(self):
        response = self.client.post(self.url, self.payload(email='bob@example.com'))
        self.assertContains(response, 'Another account already uses this email address.')

    def test_phone_must_be_pakistani_mobile(self):
        response = self.client.post(self.url, self.payload(contact_info='12345'))
        self.assertContains(response, 'valid Pakistani mobile number')

    def test_non_image_and_wrong_format_rejected(self):
        fake = SimpleUploadedFile('x.png', b'not an image', content_type='image/png')
        self.assertContains(self.client.post(self.url, self.payload(profile_picture=fake)), 'not a valid image')
        gif = _png_upload('x.gif', 'GIF', 'image/gif')
        self.assertContains(self.client.post(self.url, self.payload(profile_picture=gif)), 'Only JPG, PNG or WEBP')

    def test_staff_cannot_open_student_profile(self):
        self.client.logout()
        self.login_as(self.warden)
        self.assertEqual(self.client.get(self.url).status_code, 403)


class PortalNotificationTests(RoleTestBase):
    """Header bell notifications: right audience, no cross-role leaks, read state per user."""

    def inbox(self, user):
        from hostel.models import PortalNotification
        return PortalNotification.objects.filter(recipient=user)

    def file_complaint(self, student):
        self.client.force_login(student.user)
        self.client.post(reverse('submit_complaint'), {'complaint_description': 'Fan is broken in my room',
                                                       'complaint_type': 'Maintenance'})
        self.client.logout()

    def test_complaint_reaches_only_the_assigned_warden(self):
        self.file_complaint(self.student_a)
        note = self.inbox(self.warden).get()
        self.assertEqual(note.portal_module, 'COMPLAINTS')
        self.assertEqual(note.target_role, roles.WARDEN)
        self.assertIn('Alice', note.message)
        for user in (self.owner, self.uni_admin, self.student_a.user, self.student_b.user):
            self.assertFalse(self.inbox(user).exists(), user.username)

    def test_warden_of_other_hostel_is_not_notified(self):
        other = make_user('warden_b', roles.WARDEN)
        Profile.objects.get(user=other).assigned_hostels.add(self.hostel_b)
        self.file_complaint(self.student_a)
        self.assertTrue(self.inbox(self.warden).exists())
        self.assertFalse(self.inbox(other).exists())

    def test_reviewing_a_complaint_notifies_the_student(self):
        self.file_complaint(self.student_a)
        self.client.force_login(self.warden)
        self.client.get(reverse('list_complaints'))
        self.assertEqual(self.inbox(self.student_a.user).filter(portal_module='COMPLAINTS').count(), 1)

    def test_visitor_flow_notifies_warden_then_student(self):
        self.client.force_login(self.student_a.user)
        self.client.post(reverse('request_visitor'), {
            'visitor_name': 'Uncle', 'contact_info': '0300-1234567', 'cnic': '12345-1234567-1',
            'purpose_of_visit': 'Family visit', 'time_in': _future(1, 10), 'time_out': _future(1, 12)})
        self.assertTrue(self.inbox(self.warden).filter(portal_module='VISITORS').exists())
        vr = VisitorRequest.objects.get(student=self.student_a)
        self.client.force_login(self.warden)
        self.client.post(reverse('admin_manage_visitor_requests'), {'request_id': vr.pk, 'status': 'APPROVED'})
        note = self.inbox(self.student_a.user).get(portal_module='VISITORS')
        self.assertEqual(note.level, 'success')
        self.assertIn('approved', note.message)

    def test_registration_notifies_owner_and_warden_signup_notifies_admin(self):
        self.client.post(reverse('register'), {
            'registration_type': 'warden', 'name': 'Wendy New', 'email': 'wendy@example.com',
            'username': 'wendy', 'password': PASSWORD, 'confirm_password': PASSWORD})
        self.assertTrue(self.inbox(self.owner).filter(portal_module='USERS', title__contains='Warden').exists())
        self.assertTrue(self.inbox(self.uni_admin).filter(title='New warden registered').exists())
        self.assertFalse(self.inbox(self.warden).exists())
        self.assertFalse(self.inbox(self.student_a.user).exists())

    def test_role_change_notifies_owner_and_target(self):
        target = make_user('promoted', roles.WARDEN)
        other_owner = make_user('owner2', roles.PLATFORM_OWNER)
        self.client.force_login(self.owner)
        self.client.post(reverse('platform_owner_users'),
                         {'user_id': target.pk, 'action': 'change_role', 'role': roles.UNIVERSITY_ADMIN})
        self.assertTrue(self.inbox(other_owner).filter(title='Role changed').exists())
        self.assertFalse(self.inbox(self.owner).filter(title='Role changed').exists())  # the actor isn't told
        self.assertTrue(self.inbox(target).filter(title='Your role changed').exists())

    def test_feed_and_mark_read_are_scoped_to_the_user(self):
        self.file_complaint(self.student_a)
        note = self.inbox(self.warden).get()

        self.client.force_login(self.student_a.user)
        feed = self.client.get(reverse('notifications_feed')).json()
        self.assertEqual(feed['items'], [])
        response = self.client.post(reverse('notification_read', args=[note.pk]), HTTP_ACCEPT='application/json')
        self.assertEqual(response.status_code, 404)  # can't touch someone else's

        self.client.force_login(self.warden)
        feed = self.client.get(reverse('notifications_feed')).json()
        self.assertEqual(feed['unread'], 1)
        self.assertEqual(feed['items'][0]['module_label'], 'Complaints')
        data = self.client.post(reverse('notification_read', args=[note.pk]),
                                HTTP_ACCEPT='application/json', HTTP_X_REQUESTED_WITH='XMLHttpRequest').json()
        self.assertEqual(data['unread'], 0)
        self.assertEqual(data['url'], reverse('view_complaint', args=[note.url.rstrip('/').split('/')[-1]]))
        note.refresh_from_db()
        self.assertTrue(note.is_read)
        self.assertIsNotNone(note.read_at)

    def test_mark_read_without_js_redirects_to_target(self):
        self.file_complaint(self.student_a)
        note = self.inbox(self.warden).get()
        self.client.force_login(self.warden)
        response = self.client.post(reverse('notification_read', args=[note.pk]))
        self.assertRedirects(response, note.url, fetch_redirect_response=False)

    def test_mark_all_read(self):
        self.file_complaint(self.student_a)
        self.file_complaint(self.student_a)
        self.client.force_login(self.warden)
        self.assertEqual(self.inbox(self.warden).filter(is_read=False).count(), 2)
        self.client.post(reverse('notifications_read_all'), HTTP_ACCEPT='application/json')
        self.assertFalse(self.inbox(self.warden).filter(is_read=False).exists())

    def test_notifications_page_filters(self):
        self.file_complaint(self.student_a)
        self.client.force_login(self.warden)
        page = self.client.get(reverse('notifications'))
        self.assertContains(page, 'New complaint filed')
        self.assertContains(page, 'Complaints')
        self.assertNotContains(self.client.get(reverse('notifications') + '?module=FEES'), 'New complaint filed')
        self.client.post(reverse('notifications_read_all'))
        self.assertContains(self.client.get(reverse('notifications') + '?show=unread'), 'No unread notifications.')

    def test_bell_is_on_every_portal(self):
        for user, url_name in ((self.owner, 'platform_owner_dashboard'),
                               (self.uni_admin, 'university_admin_dashboard'),
                               (self.warden, 'warden_dashboard'),
                               (self.student_a.user, 'student_dashboard')):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                response = self.client.get(reverse(url_name))
                self.assertContains(response, 'id="nbBtn"')
                self.assertContains(response, 'Mark all as read')

    def test_unread_badge_counts_and_decrements(self):
        self.file_complaint(self.student_a)
        self.client.force_login(self.warden)
        self.assertContains(self.client.get(reverse('warden_dashboard')), '<span class="nb-count" id="nbCount">1</span>', html=False)
        note = self.inbox(self.warden).get()
        self.client.post(reverse('notification_read', args=[note.pk]))
        self.assertContains(self.client.get(reverse('warden_dashboard')), 'id="nbCount" hidden')

    def test_notice_reaches_students_only(self):
        self.client.force_login(self.uni_admin)
        self.client.post(reverse('add_notice'), {'title': 'Water outage', 'content': 'No water on Sunday morning.'})
        self.assertTrue(self.inbox(self.student_a.user).filter(portal_module='NOTICES').exists())
        self.assertTrue(self.inbox(self.student_b.user).filter(portal_module='NOTICES').exists())
        self.assertFalse(self.inbox(self.warden).exists())
        self.assertFalse(self.inbox(self.owner).exists())

    def test_failed_email_alerts_the_owner(self):
        from hostel.utils.email import send_notification

        with override_settings(EMAIL_BACKEND='hostel.tests.BrokenBackend'):
            send_notification('test', 'Subject', 'Body', ['x@example.com'])
        self.assertTrue(self.inbox(self.owner).filter(portal_module='SYSTEM').exists())
        self.assertFalse(self.inbox(self.uni_admin).exists())


class BrokenBackend:
    def __init__(self, *args, **kwargs):
        pass

    def send_messages(self, messages):
        raise OSError('SMTP down')

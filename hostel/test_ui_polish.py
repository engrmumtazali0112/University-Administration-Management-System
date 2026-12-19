"""
Tests for the profile, photo and page-polish work (staff profiles, Add Student page, list pages).

Run with:  python manage.py test hostel
They use a throwaway test database and a temporary MEDIA_ROOT; your db.sqlite3 and media are never touched.
"""
import io
import shutil
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from hostel import roles
from hostel.models import Room
from hostel.tests import make_hostel, make_student, make_user

TEMP_MEDIA = tempfile.mkdtemp(prefix='hostel-test-media-')


def png(name='photo.png'):
    buf = io.BytesIO()
    Image.new('RGB', (64, 64), 'blue').save(buf, 'PNG')
    return SimpleUploadedFile(name, buf.getvalue(), content_type='image/png')


@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class UiPolishTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.hostel = make_hostel('Polish Hostel')
        cls.room = Room.objects.create(Room_Type='Two Seater', Capacity=2, Location='A', Room_No='P-1',
                                       Floor_No=1, Hostel_ID=cls.hostel, Price=10000)
        cls.owner = make_user('owner', roles.PLATFORM_OWNER)
        cls.admin = make_user('uniadmin', roles.UNIVERSITY_ADMIN)
        cls.warden = make_user('warden', roles.WARDEN)
        cls.warden.profile.assigned_hostels.add(cls.hostel)
        cls.student = make_student('sara', cls.hostel, cls.room, 'REG-P1')

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TEMP_MEDIA, ignore_errors=True)

    def test_add_student_page_loads(self):
        for user in (self.owner, self.admin):
            self.client.force_login(user)
            self.assertEqual(self.client.get(reverse('add_student')).status_code, 200)

    def test_sidebar_has_no_duplicate_profile_link(self):
        """The profile lives in the sidebar footer card only, linked to each role's own profile page."""
        expected = {
            self.owner: ('platform_owner_dashboard', 'platform_owner_profile'),
            self.admin: ('university_admin_dashboard', 'university_admin_profile'),
            self.warden: ('warden_dashboard', 'warden_profile'),
            self.student.user: ('student_dashboard', 'std_profile'),
        }
        for user, (dashboard, profile) in expected.items():
            self.client.force_login(user)
            page = self.client.get(reverse(dashboard)).content.decode()
            self.assertNotIn('<span class="sb-text">My Profile</span>', page, user.username)
            self.assertIn(f'class="sb-profile-main" href="{reverse(profile)}"', page, user.username)
            self.assertIn('data-tip="View / Edit Profile"', page, user.username)

    def test_complaints_list_uses_new_table(self):
        self.client.force_login(self.warden)
        page = self.client.get(reverse('list_complaints')).content.decode()
        self.assertIn('class="ul-table"', page)
        self.assertNotIn('complaints-table', page)

    def test_my_profile_redirects_to_role_page(self):
        expected = {
            self.warden: 'warden_profile',
            self.admin: 'university_admin_profile',
            self.owner: 'platform_owner_profile',
        }
        for user, name in expected.items():
            self.client.force_login(user)
            response = self.client.get(reverse('my_profile'))
            self.assertRedirects(response, reverse(name), fetch_redirect_response=False)

    def test_staff_profile_pages_respect_roles(self):
        self.client.force_login(self.warden)
        self.assertEqual(self.client.get(reverse('warden_profile')).status_code, 200)
        self.assertEqual(self.client.get(reverse('university_admin_profile')).status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse('university_admin_profile')).status_code, 200)
        self.assertEqual(self.client.get(reverse('platform_owner_profile')).status_code, 403)
        self.client.force_login(self.student.user)
        self.assertEqual(self.client.get(reverse('warden_profile')).status_code, 403)

    def test_staff_profile_update_with_photo(self):
        self.client.force_login(self.warden)
        response = self.client.post(reverse('warden_profile'), {
            'first_name': 'Wasif', 'last_name': 'Khan', 'email': 'wasif@example.org',
            'contact_info': '03011234567', 'department': 'Operations', 'address': 'Block A',
            'bio': 'Night warden', 'photo': png(),
        })
        self.assertRedirects(response, reverse('warden_profile'), fetch_redirect_response=False)
        self.warden.refresh_from_db()
        self.assertEqual(self.warden.email, 'wasif@example.org')
        self.assertTrue(self.warden.profile.photo.name.startswith('profile_photos/'))
        page = self.client.get(reverse('warden_profile')).content.decode()
        self.assertIn(self.warden.profile.photo.url, page)

    def test_staff_profile_rejects_bad_email(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse('university_admin_profile'), {
            'first_name': 'Uni', 'last_name': 'Admin', 'email': 'not-an-email'})
        self.assertEqual(response.status_code, 200)
        self.admin.refresh_from_db()
        self.assertNotEqual(self.admin.email, 'not-an-email')

    def test_list_pages_render(self):
        self.client.force_login(self.admin)
        for url in (reverse('list_students') + '?fee_status=NOT_PAID&sort=name&direction=desc',
                    reverse('add_mess_menu'),
                    reverse('manage_attendance') + '?meal=LN&date=2026-01-05&student=sara'):
            self.assertEqual(self.client.get(url).status_code, 200, url)

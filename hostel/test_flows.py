"""
End-to-end flow and validation tests added during the UI/bug-fix audit.

Run with:  python manage.py test hostel
They use a throwaway test database; your db.sqlite3 is never touched.
"""
from datetime import timedelta
from decimal import Decimal

from django.contrib.messages import get_messages
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from hostel import roles
from hostel.models import (
    Hostel, MessAttendance, MessBill, MessPayment, MessPaymentRequest, NoticeBoard, Payment, Room,
    ShowcaseNotice, Student, StudentShowcaseNotice,
)
from hostel.tests import PASSWORD, make_hostel, make_student, make_user


def flash(response):
    return [str(m) for m in get_messages(response.wsgi_request)]


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
                   STAFF_SIGNUP_REQUIRES_APPROVAL=False, FINGERPRINT_MOCK=True)
class FlowTestBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.hostel = make_hostel('Flow Hostel')
        cls.other_hostel = make_hostel('Other Hostel')
        cls.room1 = Room.objects.create(Room_Type='Two Seater', Capacity=2, Location='A', Room_No='F-1',
                                        Floor_No=1, Hostel_ID=cls.hostel, Price=10000)
        cls.room2 = Room.objects.create(Room_Type='One Seater', Capacity=1, Location='A', Room_No='F-2',
                                        Floor_No=1, Hostel_ID=cls.hostel, Price=12000)
        cls.other_room = Room.objects.create(Room_Type='One Seater', Capacity=1, Location='B', Room_No='O-1',
                                             Floor_No=1, Hostel_ID=cls.other_hostel, Price=12000)
        cls.owner = make_user('owner', roles.PLATFORM_OWNER)
        cls.admin = make_user('uniadmin', roles.UNIVERSITY_ADMIN)
        cls.warden = make_user('warden', roles.WARDEN)
        cls.warden.profile.assigned_hostels.add(cls.hostel)
        cls.student = make_student('sara', None, None, 'REG-F1')


class AssignHostelTests(FlowTestBase):
    def test_page_renders_for_management(self):
        for user in (self.owner, self.admin):
            self.client.force_login(user)
            self.assertEqual(self.client.get(reverse('assign_hostel')).status_code, 200)

    def test_allocation_updates_rooms_and_creates_installments(self):
        self.client.force_login(self.admin)
        self.client.post(reverse('assign_hostel'), {
            'student_id': self.student.pk, 'hostel_id': self.hostel.pk, 'room_id': self.room1.pk})
        self.student.refresh_from_db()
        self.room1.refresh_from_db()
        self.assertEqual(self.student.Room_ID, self.room1)
        self.assertEqual(self.room1.Students_Alloted, 1)
        self.assertEqual(self.student.payments.count(), 8)
        self.assertEqual(self.student.total_fee, Decimal('80000'))

        # Moving to another room frees the old seat and re-prices unpaid installments.
        self.client.post(reverse('assign_hostel'), {
            'student_id': self.student.pk, 'hostel_id': self.hostel.pk, 'room_id': self.room2.pk})
        self.room1.refresh_from_db()
        self.room2.refresh_from_db()
        self.assertEqual(self.room1.Students_Alloted, 0)
        self.assertEqual(self.room2.Students_Alloted, 1)
        self.assertEqual(set(self.student.payments.values_list('Amount_Due', flat=True)), {Decimal('12000')})

    def test_room_from_another_hostel_is_rejected(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse('assign_hostel'), {
            'student_id': self.student.pk, 'hostel_id': self.hostel.pk, 'room_id': self.other_room.pk})
        self.assertNotEqual(response.status_code, 500)
        self.student.refresh_from_db()
        self.assertIsNone(self.student.Room_ID)

    def test_full_room_is_rejected(self):
        self.client.force_login(self.admin)
        make_student('full', self.hostel, self.room2, 'REG-FULL')
        Room.objects.filter(pk=self.room2.pk).update(Students_Alloted=1)
        self.client.post(reverse('assign_hostel'), {
            'student_id': self.student.pk, 'hostel_id': self.hostel.pk, 'room_id': self.room2.pk})
        self.student.refresh_from_db()
        self.assertIsNone(self.student.Room_ID)

    def test_warden_can_open_room_allocation(self):
        self.client.force_login(self.warden)
        self.assertEqual(self.client.get(reverse('assign_hostel')).status_code, 200)


class HostelAndRoomTests(FlowTestBase):
    def test_add_hostel_generates_rooms(self):
        self.client.force_login(self.admin)
        self.client.post(reverse('add_hostel'), {
            'hostel_name': 'Generated Hall', 'no_of_rooms': '3', 'no_of_students': '300',
            'one_seater': '1', 'two_seater': '2'})
        hostel = Hostel.objects.get(Hostel_Name='Generated Hall')
        self.assertEqual(Room.objects.filter(Hostel_ID=hostel).count(), 3)

    def test_add_hostel_validation(self):
        self.client.force_login(self.admin)
        cases = [
            {'hostel_name': 'Tiny', 'no_of_rooms': '1', 'no_of_students': '50', 'one_seater': '1'},
            {'hostel_name': 'Mismatch', 'no_of_rooms': '5', 'no_of_students': '300', 'one_seater': '1'},
            {'hostel_name': '', 'no_of_rooms': 'abc', 'no_of_students': ''},
        ]
        for data in cases:
            with self.subTest(data=data):
                response = self.client.post(reverse('add_hostel'), data)
                self.assertEqual(response.status_code, 200)  # form re-rendered with errors
                self.assertTrue(any('must' in m or 'add up' in m or 'required' in m for m in flash(response)))
        self.assertFalse(Hostel.objects.filter(Hostel_Name__in=['Tiny', 'Mismatch']).exists())

    def test_edit_room_cannot_drop_capacity_below_occupants(self):
        self.client.force_login(self.admin)
        make_student('occ1', self.hostel, self.room1, 'REG-O1')
        make_student('occ2', self.hostel, self.room1, 'REG-O2')
        self.client.post(reverse('edit_room', args=[self.room1.pk]), {
            'room_no': 'F-1', 'room_type': 'One Seater', 'capacity': '1', 'floor_no': '1',
            'location': 'A', 'hostel_id': self.hostel.pk})
        self.room1.refresh_from_db()
        self.assertEqual(self.room1.Capacity, 2)


class AdmitStudentTests(FlowTestBase):
    def valid(self, **overrides):
        data = {
            'first_name': 'Ali', 'last_name': 'Khan', 'email': 'ali@example.com', 'password': 'Str0ngPass',
            'registration_number': 'REG-NEW', 'contact_info': '0300-1234567', 'address': 'Street 1',
            'department': 'CS', 'father_name': 'Khan', 'hostel_id': self.hostel.pk, 'room_id': self.room1.pk,
        }
        data.update(overrides)
        return data

    def test_admit_student_allocates_and_creates_installments(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse('add_student'), self.valid())
        self.assertRedirects(response, reverse('list_students'), fetch_redirect_response=False)
        student = Student.objects.get(Registration_Number='REG-NEW')
        self.assertEqual(student.payments.count(), 8)
        self.assertEqual(roles.get_user_role(student.user), roles.STUDENT)
        self.room1.refresh_from_db()
        self.assertEqual(self.room1.Students_Alloted, 1)

    def test_invalid_admissions_are_rejected(self):
        self.client.force_login(self.admin)
        cases = {
            'weak password': self.valid(password='weak'),
            'bad email': self.valid(email='nope'),
            'bad phone': self.valid(contact_info='abc'),
            'room in other hostel': self.valid(room_id=self.other_room.pk),
            'duplicate reg no': self.valid(registration_number='REG-F1'),
            'missing room': self.valid(room_id=''),
        }
        for name, data in cases.items():
            with self.subTest(name):
                response = self.client.post(reverse('add_student'), data)
                # The form is shown again with the error and the typed values kept.
                self.assertEqual(response.status_code, 200)
                self.assertTemplateUsed(response, 'student_management/add_student.html')
                self.assertFalse(Student.objects.filter(Registration_Number='REG-NEW').exists())

    def test_delete_student_frees_seat(self):
        student = make_student('leaver', self.hostel, self.room1, 'REG-L')
        Room.objects.filter(pk=self.room1.pk).update(Students_Alloted=1)
        self.client.force_login(self.owner)
        self.client.post(reverse('delete_student', args=[student.pk]))
        self.room1.refresh_from_db()
        self.assertEqual(self.room1.Students_Alloted, 0)


class FeeStatusTests(FlowTestBase):
    def test_status_moves_from_not_paid_to_fully_paid(self):
        from hostel.allocation import allocate_student
        allocate_student(self.student, self.room1)
        self.student.refresh_from_db()
        self.assertEqual(self.student.fee_status, 'NOT_PAID')
        payments = list(self.student.payments.order_by('Installment_Number'))
        for index, payment in enumerate(payments):
            payment.Amount_Paid = payment.Amount_Due
            payment.Fee_Status = 'PAID'
            payment.Payment_Date = timezone.now()
            payment.save()
            Payment.update_student_fee_status(self.student)
            self.student.refresh_from_db()
            expected = 'FULLY_PAID' if index == len(payments) - 1 else 'PARTIALLY_PAID'
            self.assertEqual(self.student.fee_status, expected)


class MessPaymentTests(FlowTestBase):
    def setUp(self):
        self.student.Hostel_ID = self.hostel
        self.student.Room_ID = self.room1
        self.student.save()

    def attend(self, days):
        today = timezone.localdate()
        for d in range(days):
            MessAttendance.objects.create(student=self.student, date=today - timedelta(days=d),
                                          meal_time='LN', is_present=True, price_charged=100)

    def test_payment_request_needs_five_days(self):
        self.attend(4)
        self.client.force_login(self.student.user)
        response = self.client.get(reverse('payment_request_form'))
        self.assertRedirects(response, reverse('mess_bill'), fetch_redirect_response=False)

    def test_request_approve_marks_bill_paid_once(self):
        self.attend(5)
        bill = MessBill.objects.create(student=self.student, bill_month='December', bill_year=2026,
                                       total_amount=Decimal('500'))
        self.client.force_login(self.student.user)
        self.client.post(reverse('payment_request_form'), {'amount': '500', 'payment_method': 'BANK'})
        request = MessPaymentRequest.objects.get(student=self.student)
        self.assertEqual(request.status, 'PENDING')

        # A second request while one is pending is refused.
        self.client.post(reverse('payment_request_form'), {'amount': '10', 'payment_method': 'CASH'})
        self.assertEqual(MessPaymentRequest.objects.filter(student=self.student).count(), 1)

        self.client.force_login(self.admin)
        url = reverse('process_payment_request', args=[request.pk])
        self.client.post(url, {'action': 'approve'})
        self.client.post(url, {'action': 'approve'})  # double click must not pay twice
        bill.refresh_from_db()
        self.assertTrue(bill.paid_status)
        self.assertEqual(MessPayment.objects.filter(student=self.student).count(), 1)
        self.assertEqual(MessPayment.objects.get(student=self.student).payment_method, 'BANK')

    def test_reject_requires_reason(self):
        request = MessPaymentRequest.objects.create(student=self.student, amount=100, status='PENDING',
                                                    request_date=timezone.now())
        self.client.force_login(self.admin)
        url = reverse('process_payment_request', args=[request.pk])
        self.client.post(url, {'action': 'reject'})
        request.refresh_from_db()
        self.assertEqual(request.status, 'PENDING')
        self.client.post(url, {'action': 'reject', 'admin_note': 'Screenshot unreadable'})
        request.refresh_from_db()
        self.assertEqual(request.status, 'REJECTED')

    def test_mock_fingerprint_capture(self):
        self.client.force_login(self.student.user)
        response = self.client.get(reverse('fingerprint_service_status'))
        self.assertEqual(response.status_code, 200)


class NoticeTests(FlowTestBase):
    def setUp(self):
        self.student.Hostel_ID = self.hostel
        self.student.Room_ID = self.room1
        self.student.save()

    def test_expired_notice_is_hidden_from_students(self):
        from hostel.models import Admin
        author = Admin.objects.create(Name='uniadmin', Email='uniadmin@example.com', Contact_Information='x',
                                      Admin_Role='University Admin')
        NoticeBoard.objects.create(Title='Old notice', Content='This one has expired already.',
                              Expiry_Date=timezone.now() - timedelta(days=1), Admin_ID=author)
        NoticeBoard.objects.create(Title='Live notice', Content='This one is still current.',
                              Expiry_Date=timezone.now() + timedelta(days=1), Admin_ID=author)
        self.client.force_login(self.student.user)
        body = self.client.get(reverse('student_notices')).content.decode()
        self.assertIn('Live notice', body)
        self.assertNotIn('Old notice', body)

    def test_add_notice_validation(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse('add_notice'), {'title': '', 'content': 'short'})
        self.assertNotEqual(response.status_code, 500)
        self.assertFalse(NoticeBoard.objects.exists())

    def test_fine_can_be_marked_paid(self):
        notice = ShowcaseNotice.objects.create(title='Late return', description='Returned after curfew.',
                                               notice_type='fine', fine_amount=500,
                                               created_by=self.warden)
        link = StudentShowcaseNotice.objects.create(student=self.student, notice=notice)
        self.client.force_login(self.warden)
        self.client.post(reverse('mark_showcase_fine_paid', args=[link.pk]))
        link.refresh_from_db()
        self.assertTrue(link.paid)


class ValidationTests(FlowTestBase):
    def setUp(self):
        self.student.Hostel_ID = self.hostel
        self.student.Room_ID = self.room1
        self.student.save()

    def test_visitor_request_rejects_bad_cnic_and_times(self):
        from hostel.models import VisitorRequest
        self.client.force_login(self.student.user)
        start = timezone.localtime() + timedelta(days=1)
        self.client.post(reverse('request_visitor'), {
            'visitor_name': 'Guest', 'contact_info': '0300-1234567', 'cnic': '123',
            'purpose_of_visit': 'Visit', 'time_in': start.strftime('%Y-%m-%dT%H:%M'),
            'time_out': (start - timedelta(hours=1)).strftime('%Y-%m-%dT%H:%M')})
        self.assertFalse(VisitorRequest.objects.exists())

    def test_complaint_needs_description(self):
        from hostel.models import Complaint
        self.client.force_login(self.student.user)
        response = self.client.post(reverse('submit_complaint'), {'complaint_type': 'Facility', 'complaint_description': ''})
        self.assertNotEqual(response.status_code, 500)
        self.assertFalse(Complaint.objects.exists())

    def test_invalid_ids_do_not_500(self):
        self.client.force_login(self.owner)
        for url in ('/hostel/students/edit/999999/', '/hostel/rooms/edit/999999/', '/hostel/hostels/edit/999999/',
                    '/hostel/admin/payment-requests/999999/'):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 404)

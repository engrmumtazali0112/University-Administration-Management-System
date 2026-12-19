"""
Hostel & Room Assignment workflow: role permissions, Warden allocation, the room form and
the allocation notifications.

Run with:  python manage.py test hostel
"""
from django.urls import reverse

from hostel import roles
from hostel.models import Hostel, PortalNotification, Room, Student
from hostel.test_flows import FlowTestBase, flash
from hostel.tests import make_student, make_user


class RoomAllocationTestBase(FlowTestBase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.warden2 = make_user('warden_b', roles.WARDEN)          # same hostel as cls.warden
        cls.warden2.profile.assigned_hostels.add(cls.hostel)
        cls.other_warden = make_user('warden_other', roles.WARDEN)  # only the other hostel
        cls.other_warden.profile.assigned_hostels.add(cls.other_hostel)

    def assign(self, user, student, room):
        self.client.force_login(user)
        return self.client.post(reverse('assign_hostel'), {
            'student_id': student.pk, 'hostel_id': room.Hostel_ID_id, 'room_id': room.pk, 'notes': 'test'})

    def inbox(self, user):
        return list(PortalNotification.objects.filter(recipient=user).order_by('-pk'))


class PermissionTests(RoomAllocationTestBase):
    def test_warden_cannot_reach_hostel_or_room_crud(self):
        self.client.force_login(self.warden)
        urls = [
            reverse('add_hostel'), reverse('edit_hostel', args=[self.hostel.pk]),
            reverse('delete_hostel', args=[self.hostel.pk]), reverse('add_room'),
            reverse('edit_room', args=[self.room1.pk]), reverse('delete_room', args=[self.room1.pk]),
        ]
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 403, url)
            self.assertEqual(self.client.post(url, {}).status_code, 403, url)
        self.assertTrue(Room.objects.filter(pk=self.room1.pk).exists())
        self.assertTrue(Hostel.objects.filter(pk=self.hostel.pk).exists())

    def test_student_cannot_reach_allocation_or_crud(self):
        student = make_student('stu_perm', self.hostel, None, 'REG-PERM')
        self.client.force_login(student.user)
        for url in (reverse('assign_hostel'), reverse('warden_assign_student'), reverse('add_room'),
                    reverse('edit_room', args=[self.room1.pk]),
                    reverse('unassign_student_room', args=[student.pk])):
            self.assertEqual(self.client.get(url).status_code, 403, url)

    def test_warden_opens_allocation_page_scoped_to_own_hostels(self):
        make_student('elsewhere', self.other_hostel, self.other_room, 'REG-ELSE')
        self.client.force_login(self.warden)
        response = self.client.get(reverse('warden_assign_student') + '?show=all')
        self.assertEqual(response.status_code, 200)
        listed = {s.pk for s in response.context['page_obj']}
        self.assertIn(self.student.pk, listed)  # unassigned pool
        self.assertFalse(Student.objects.filter(pk__in=listed, Hostel_ID=self.other_hostel).exists())
        self.assertEqual([g['hostel'] for g in response.context['grid']], [self.hostel])
        self.assertContains(response, 'Occupancy grid')
        self.assertNotContains(response, reverse('add_room'))

    def test_management_can_crud_rooms(self):
        for user in (self.owner, self.admin):
            self.client.force_login(user)
            self.assertEqual(self.client.get(reverse('add_room')).status_code, 200)
            self.assertEqual(self.client.get(reverse('edit_room', args=[self.room1.pk])).status_code, 200)

    def test_sidebar_links_per_role(self):
        self.client.force_login(self.warden)
        page = self.client.get(reverse('list_rooms')).content.decode()
        self.assertIn(reverse('warden_assign_student'), page)
        self.assertNotIn('>Add Room<', page.replace('</i>', '>'))
        self.client.force_login(self.admin)
        page = self.client.get(reverse('list_rooms')).content.decode()
        self.assertIn(reverse('add_room'), page)
        self.assertIn(reverse('add_hostel'), page)


class WardenAllocationTests(RoomAllocationTestBase):
    def test_warden_assigns_student_and_everyone_is_notified(self):
        self.assign(self.warden, self.student, self.room1)
        self.student.refresh_from_db()
        self.room1.refresh_from_db()
        self.assertEqual(self.student.Room_ID, self.room1)
        self.assertEqual(self.student.Hostel_ID, self.hostel)
        self.assertEqual(self.room1.Students_Alloted, 1)
        self.assertEqual(self.student.payments.count(), 8)

        mine = self.inbox(self.student.user)
        self.assertEqual(len(mine), 1)
        self.assertEqual(mine[0].message, f"You have been assigned to Room F-1 (Two Seater) in {self.hostel.Hostel_Name}.")
        self.assertEqual(mine[0].url, reverse('student_dashboard'))
        staff_text = f"Student Sara Test assigned to Room F-1 in {self.hostel.Hostel_Name} (occupancy 1/2)."
        for user in (self.warden2, self.admin, self.owner):
            self.assertEqual([n.message for n in self.inbox(user)], [staff_text], user.username)
        self.assertEqual(self.inbox(self.warden), [])        # the actor
        self.assertEqual(self.inbox(self.other_warden), [])  # another hostel's warden

    def test_full_room_is_blocked_with_clear_error(self):
        make_student('occupant', self.hostel, self.room2, 'REG-OCC')
        Room.objects.filter(pk=self.room2.pk).update(Students_Alloted=1)
        response = self.assign(self.warden, self.student, self.room2)
        self.student.refresh_from_db()
        self.assertIsNone(self.student.Room_ID)
        self.assertTrue(any('is full' in m for m in flash(response)), flash(response))
        self.assertEqual(self.inbox(self.student.user), [])

    def test_warden_cannot_use_another_hostels_room(self):
        self.assign(self.warden, self.student, self.other_room)
        self.student.refresh_from_db()
        self.assertIsNone(self.student.Room_ID)
        self.other_room.refresh_from_db()
        self.assertEqual(self.other_room.Students_Alloted, 0)

    def test_warden_cannot_move_a_student_from_another_hostel(self):
        outsider = make_student('outsider', self.other_hostel, None, 'REG-OUT')
        self.assign(self.warden, outsider, self.room1)
        outsider.refresh_from_db()
        self.assertIsNone(outsider.Room_ID)

    def test_move_frees_old_room_and_notifies(self):
        self.assign(self.admin, self.student, self.room1)
        PortalNotification.objects.all().delete()
        self.assign(self.warden, self.student, self.room2)
        self.room1.refresh_from_db()
        self.room2.refresh_from_db()
        self.assertEqual((self.room1.Students_Alloted, self.room2.Students_Alloted), (0, 1))
        note = self.inbox(self.student.user)[0]
        self.assertIn("moved to Room F-2 (One Seater)", note.message)
        self.assertIn("previous room F-1", note.message)
        self.assertIn("freed", note.message)
        self.assertIn("moved from Room F-1 to Room F-2", self.inbox(self.admin)[0].message)
        self.assertIn("moved from Room F-1 to Room F-2", self.inbox(self.warden2)[0].message)

    def test_remove_student_from_room(self):
        self.assign(self.admin, self.student, self.room1)
        PortalNotification.objects.all().delete()
        self.client.force_login(self.warden)
        self.assertEqual(self.client.get(reverse('unassign_student_room', args=[self.student.pk])).status_code, 302)
        self.student.refresh_from_db()
        self.assertIsNotNone(self.student.Room_ID)  # GET never removes

        self.client.post(reverse('unassign_student_room', args=[self.student.pk]))
        self.student.refresh_from_db()
        self.room1.refresh_from_db()
        self.assertIsNone(self.student.Room_ID)
        self.assertIsNone(self.student.Hostel_ID)
        self.assertEqual(self.room1.Students_Alloted, 0)
        self.assertTrue(self.room1.is_available)
        self.assertIn("has been removed", self.inbox(self.student.user)[0].message)
        self.assertIn("removed from Room F-1", self.inbox(self.owner)[0].message)
        self.assertIn("removed from Room F-1", self.inbox(self.warden2)[0].message)

    def test_warden_cannot_remove_student_of_another_hostel(self):
        outsider = make_student('outsider2', self.other_hostel, self.other_room, 'REG-OUT2')
        Room.objects.filter(pk=self.other_room.pk).update(Students_Alloted=1)
        self.client.force_login(self.warden)
        response = self.client.post(reverse('unassign_student_room', args=[outsider.pk]))
        self.assertEqual(response.status_code, 403)
        outsider.refresh_from_db()
        self.assertEqual(outsider.Room_ID, self.other_room)

    def test_student_dashboard_shows_room_details(self):
        self.assign(self.warden, self.student, self.room1)
        self.client.force_login(self.student.user)
        response = self.client.get(reverse('student_dashboard'))
        self.assertContains(response, 'F-1')
        self.assertContains(response, 'Two Seater')
        self.assertContains(response, '1 of 2 beds taken')


class RoomFormTests(RoomAllocationTestBase):
    def post_room(self, url, **fields):
        data = {'hostel_id': self.hostel.pk, 'room_no': 'N-1', 'room_type': 'Three Seater',
                'floor_no': '2', 'location': 'Block N'}
        data.update(fields)
        return self.client.post(url, data)

    def test_add_room_sets_capacity_from_type(self):
        self.client.force_login(self.admin)
        response = self.post_room(reverse('add_room'))
        self.assertRedirects(response, reverse('view_hostel_rooms', args=[self.hostel.pk]))
        room = Room.objects.get(Hostel_ID=self.hostel, Room_No='N-1')
        self.assertEqual((room.Capacity, room.Floor_No, room.Students_Alloted), (3, 2, 0))

    def test_add_room_inline_errors(self):
        self.client.force_login(self.admin)
        response = self.post_room(reverse('add_room'), room_no='F-1', floor_no='0', location='')
        self.assertEqual(response.status_code, 400)
        errors = response.context['errors']
        self.assertIn('already has a room F-1', errors['room_no'])
        self.assertEqual(errors['floor_no'], 'Floor number must be 1 or higher.')
        self.assertEqual(errors['location'], 'Location is required.')
        self.assertContains(response, 'uf-error', status_code=400)

    def test_same_room_number_allowed_in_another_hostel(self):
        self.client.force_login(self.owner)
        self.post_room(reverse('add_room'), hostel_id=self.other_hostel.pk, room_no='F-1')
        self.assertTrue(Room.objects.filter(Hostel_ID=self.other_hostel, Room_No='F-1').exists())

    def test_edit_room_updates_and_keeps_occupancy(self):
        make_student('resident', self.hostel, self.room1, 'REG-RES')
        self.client.force_login(self.admin)
        page = self.client.get(reverse('edit_room', args=[self.room1.pk]))
        self.assertContains(page, 'Update Room')
        self.assertContains(page, 'uf-btn-success')
        self.post_room(reverse('edit_room', args=[self.room1.pk]), room_no='F-1', room_type='Four Seater',
                       floor_no='3', location='Moved')
        self.room1.refresh_from_db()
        self.assertEqual((self.room1.Capacity, self.room1.Floor_No, self.room1.Students_Alloted), (4, 3, 1))

    def test_edit_room_cannot_shrink_below_occupants(self):
        make_student('r1', self.hostel, self.room1, 'REG-R1')
        make_student('r2', self.hostel, self.room1, 'REG-R2')
        self.client.force_login(self.admin)
        response = self.post_room(reverse('edit_room', args=[self.room1.pk]), room_no='F-1', room_type='One Seater')
        self.assertEqual(response.status_code, 400)
        self.assertIn('room_type', response.context['errors'])
        self.room1.refresh_from_db()
        self.assertEqual(self.room1.Capacity, 2)

    def test_hostel_delete_is_post_only_and_blocked_with_residents(self):
        make_student('livein', self.hostel, self.room1, 'REG-LIVE')
        self.client.force_login(self.admin)
        self.client.get(reverse('delete_hostel', args=[self.hostel.pk]))
        self.client.post(reverse('delete_hostel', args=[self.hostel.pk]))
        self.assertTrue(Hostel.objects.filter(pk=self.hostel.pk).exists())
        empty = Hostel.objects.create(Hostel_Name='Empty Hall', No_Of_Students=300, No_Of_Rooms=0)
        self.client.post(reverse('delete_hostel', args=[empty.pk]))
        self.assertFalse(Hostel.objects.filter(pk=empty.pk).exists())

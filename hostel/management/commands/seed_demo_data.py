"""
Seed clean, realistic demo data for the four UniAdmin portals.

    python manage.py seed_demo_data            # seed an empty database
    python manage.py seed_demo_data --reset    # back up db.sqlite3, wipe ALL data, then seed
    python manage.py seed_demo_data --reset --noinput   # same, without the "type yes" prompt

Every demo account uses the same password (DEMO_PASSWORD below).

What --reset does
  1. On SQLite, copies the database to db.sqlite3.bak-before-seed-YYYYMMDD
     (adds -HHMMSS if that file already exists) with SQLite's online backup API.
  2. Runs Django's `flush`: deletes every row in every table (users, students,
     hostels, rooms, payments, mess, complaints, visitors, notices, logs, sessions)
     but keeps the schema and the django_migrations table, so no migration is lost.
  3. Seeds the demo data below inside one transaction (all or nothing).

Without --reset the command refuses to touch a database that already has users,
so it can never silently mix demo rows into real data.
"""
import datetime
import sqlite3
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.contrib.auth import authenticate
from django.contrib.auth.models import User
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.utils import timezone

from hostel import roles
from hostel.allocation import allocate_student, ensure_room_types
from hostel.models import (
    Admin, AuditLog, Complaint, FeeReminder, Hostel, MessAttendance, MessBill, MessMembership,
    MessMenu, MessPaymentRequest, NoticeBoard, NotificationLog, Payment, Profile, Room,
    ShowcaseNotice, Student, StudentShowcaseNotice, StripePayment, Visitor, VisitorRequest,
)

DEMO_PASSWORD = 'Gani12@#,.'
EMAIL_DOMAIN = 'uniadmin.edu'

STAFF_ACCOUNTS = [
    # username, first, last, role
    ('owner', 'Platform', 'Owner', roles.PLATFORM_OWNER),
    ('uadmin', 'University', 'Admin', roles.UNIVERSITY_ADMIN),
    ('warden1', 'Warden', 'One', roles.WARDEN),
    ('warden2', 'Warden', 'Two', roles.WARDEN),
]

# (first, last, father, city)
STUDENTS = [
    ('Ali', 'Raza', 'Muhammad Raza', 'Peshawar'),
    ('Sara', 'Khan', 'Imran Khan', 'Mardan'),
    ('Bilal', 'Ahmed', 'Nadeem Ahmed', 'Abbottabad'),
    ('Ayesha', 'Malik', 'Tariq Malik', 'Islamabad'),
    ('Usman', 'Tariq', 'Tariq Mehmood', 'Swat'),
    ('Hina', 'Shah', 'Sajjad Shah', 'Kohat'),
    ('Hamza', 'Iqbal', 'Javed Iqbal', 'Lahore'),
    ('Zainab', 'Noor', 'Noor Muhammad', 'Charsadda'),
    ('Daniyal', 'Khan', 'Asif Khan', 'Nowshera'),
    ('Maryam', 'Fatima', 'Abdul Ghani', 'Rawalpindi'),
]

# Hostel layout: name, prefix, rooms per type, price per semester (Rs.) per type.
HOSTELS = [
    {
        'name': 'Hostel A', 'prefix': 'A', 'warden': 'warden1',
        'rooms': {'One Seater': 2, 'Two Seater': 3, 'Three Seater': 2, 'Four Seater': 2},
        'prices': {'One Seater': 30000, 'Two Seater': 25000, 'Three Seater': 21000, 'Four Seater': 18000},
    },
    {
        'name': 'Hostel B', 'prefix': 'B', 'warden': 'warden2',
        'rooms': {'One Seater': 1, 'Two Seater': 2, 'Three Seater': 2, 'Four Seater': 1},
        'prices': {'One Seater': 28000, 'Two Seater': 23000, 'Three Seater': 19500, 'Four Seater': 16500},
    },
]

# student number -> room number. Gives full rooms (A-101, A-103, B-101, B-104) and
# partly filled ones (A-104, A-106, A-108, B-102).
ALLOCATION = {
    1: 'A-101',                     # 1-seater, full
    2: 'A-103', 3: 'A-103',         # 2-seater, full
    4: 'A-104',                     # 2-seater, 1/2
    5: 'A-106', 6: 'A-106',         # 3-seater, 2/3
    7: 'A-108',                     # 4-seater, 1/4
    8: 'B-101',                     # 1-seater, full
    9: 'B-102',                     # 2-seater, 1/2
    10: 'B-104',                    # 3-seater, 1/3  (B-103 left empty)
}

# student number -> list of (installments to pay, mode). 8 = fully paid.
FEE_PLAN = {
    1: [(2, 'STRIPE'), (6, 'BANK')],   # FULLY_PAID (2 Stripe test payments + bank vouchers)
    2: [(8, 'CASH')],                  # FULLY_PAID
    3: [(1, 'STRIPE')],                # PARTIALLY_PAID
    4: [(2, 'BANK')],                  # PARTIALLY_PAID
    5: [(3, 'CASH')],                  # PARTIALLY_PAID
    6: [(1, 'BANK')],                  # PARTIALLY_PAID
    # 7-10: NOT_PAID
}

MEALS = [
    (MessMenu.BREAKFAST, 'Paratha, omelette, chai', Decimal('150')),
    (MessMenu.LUNCH, 'Chicken pulao, raita, salad', Decimal('250')),
    (MessMenu.EVENING_TEA, 'Tea / squash with biscuits', Decimal('80')),
    (MessMenu.DINNER, 'Daal mash, chicken karahi, roti', Decimal('300')),
]

# student number -> days attended (yesterday backwards). Nobody gets exactly 4 days,
# so marking today's attendance never lands on the 5-day auto-Stripe hook.
MESS_DAYS = {1: 6, 2: 5, 3: 3, 4: 2, 5: 1}


def email_for(username):
    return f'{username}@{EMAIL_DOMAIN}'


class Command(BaseCommand):
    help = "Seed demo accounts and data for all four portals (use --reset to back up and wipe first)."

    def add_arguments(self, parser):
        parser.add_argument('--reset', action='store_true',
                            help='Back up the SQLite DB, delete ALL existing data (flush), then seed.')
        parser.add_argument('--noinput', '--no-input', action='store_true', dest='noinput',
                            help='Do not ask for confirmation before --reset.')
        parser.add_argument('--no-backup', action='store_true',
                            help='Skip the automatic SQLite backup taken by --reset.')

    # ------------------------------------------------------------------ entry point

    def handle(self, *args, **opts):
        user_count = User.objects.count()
        if opts['reset']:
            if not opts['noinput']:
                self.stdout.write(self.style.WARNING(
                    f"This deletes ALL data in '{connection.settings_dict['NAME']}' "
                    f"({user_count} users, {Student.objects.count()} students, {Hostel.objects.count()} hostels) "
                    "and replaces it with demo data."))
                if input("Type 'yes' to continue: ").strip().lower() != 'yes':
                    raise CommandError('Cancelled. Nothing was changed.')
            if not opts['no_backup']:
                self.backup_sqlite()
            call_command('flush', interactive=False, verbosity=0)
            self.stdout.write(self.style.SUCCESS('Database flushed (schema and migration history kept).'))
        elif user_count:
            raise CommandError(
                f'The database already has {user_count} user(s). Nothing was changed.\n'
                'Run "python manage.py seed_demo_data --reset" to back it up, wipe it and re-seed.')

        self.now = timezone.now()
        self.today = timezone.localdate()
        with transaction.atomic():
            self.seed()
        self.verify_and_report()

    # ------------------------------------------------------------------ backup

    def backup_sqlite(self):
        db = connection.settings_dict
        if db['ENGINE'] != 'django.db.backends.sqlite3':
            self.stdout.write(self.style.WARNING(
                f"Not SQLite ({db['ENGINE']}): no automatic backup taken. Back up the database yourself."))
            return
        src = Path(db['NAME'])
        if not src.exists():
            return
        stamp = timezone.localtime().strftime('%Y%m%d')
        dest = src.with_name(f'{src.name}.bak-before-seed-{stamp}')
        if dest.exists():
            dest = src.with_name(f"{src.name}.bak-before-seed-{stamp}-{timezone.localtime():%H%M%S}")
        connection.close()
        with sqlite3.connect(str(src)) as s, sqlite3.connect(str(dest)) as d:
            s.backup(d)
        self.stdout.write(self.style.SUCCESS(f'Backup written: {dest}'))

    # ------------------------------------------------------------------ seeding

    def seed(self):
        self.users = {}
        for username, first, last, role in STAFF_ACCOUNTS:
            self.users[username] = self.make_user(username, first, last, role)

        # The University Admin also needs an Admin row: complaints and notices hang off it,
        # exactly as the registration page creates it.
        ua = self.users['uadmin']
        self.admin_row = Admin.objects.create(
            Name='University Admin', Email=ua.email, Password=ua.password,
            Contact_Information='+92-91-9216700', Admin_Role='University Admin')

        self.seed_hostels()
        self.seed_students()
        self.seed_fees()
        self.seed_mess()
        self.seed_complaints()
        self.seed_notices()
        self.seed_visitors()
        self.seed_disciplinary()
        self.seed_logs()

    def make_user(self, username, first, last, role):
        user = User.objects.create_user(username=username, email=email_for(username), password=DEMO_PASSWORD,
                                        first_name=first, last_name=last)
        roles.set_user_role(user, role)  # sets Profile.role and is_staff / is_superuser
        # Demo accounts sign in straight away, without SMTP or a verification link.
        Profile.objects.filter(user=user).update(email_verified=True, email_verified_at=timezone.now())
        if not user.is_active:
            user.is_active = True
            user.save(update_fields=['is_active'])
        return user

    def seed_hostels(self):
        """Same steps as the Add Hostel page: hostel row, RoomType prices, then one Room per seat type."""
        room_types = ensure_room_types()
        word = {'One Seater': 'One', 'Two Seater': 'Two', 'Three Seater': 'Three', 'Four Seater': 'Four'}
        self.hostels, self.rooms = {}, {}
        for spec in HOSTELS:
            fields = {'Hostel_Name': spec['name'], 'No_Of_Rooms': sum(spec['rooms'].values()),
                      'No_Of_Students': 300}  # the Hostel model requires a capacity of at least 300
            for type_name, count in spec['rooms'].items():
                fields[f'{word[type_name]}_Seater_Rooms'] = count
                fields[f'{word[type_name]}_Seater_Price'] = spec['prices'][type_name]
            hostel = Hostel.objects.create(**fields)
            self.hostels[spec['prefix']] = hostel

            n = 0
            for type_name, count in spec['rooms'].items():
                rt = room_types[type_name]
                for _ in range(count):
                    floor = n // 20 + 1
                    room_no = f"{spec['prefix']}-{floor}{n % 20 + 1:02d}"
                    self.rooms[room_no] = Room.objects.create(
                        Room_Type=type_name, Capacity=rt.capacity, Location=f'{hostel.Hostel_Name}, Floor {floor}',
                        Room_No=room_no, Floor_No=floor, Students_Alloted=0, Hostel_ID=hostel,
                        room_type_info=rt, Price=spec['prices'][type_name], is_available=True)
                    n += 1

            warden_profile = Profile.objects.get(user=self.users[spec['warden']])
            warden_profile.assigned_hostels.add(hostel)

    def seed_students(self):
        self.students = {}
        for i, (first, last, father, city) in enumerate(STUDENTS, 1):
            username = f'student{i}'
            user = self.make_user(username, first, last, roles.STUDENT)
            phone = f'+92-3{(i % 5) + 1}{i % 10}-{1234560 + i * 1111}'
            Profile.objects.filter(user=user).update(contact_info=phone)
            student = Student.objects.create(
                user=user, F_Name=first, L_Name=last, FatherName=father,
                Registration_Number=f'FA21-BCS-{i:03d}', Department='Computer Science',
                Contact_Info=phone, Address=f'House {10 + i}, Street {i}, {city}, Pakistan',
                fee_status='NOT_PAID')
            # The normal allocation path: takes the seat, sets hostel/price/total fee and
            # creates the 8 semester installments.
            allocate_student(student, self.rooms[ALLOCATION[i]])
            student.refresh_from_db()
            self.students[i] = student
            self.users[username] = user

    def seed_fees(self):
        base = self.now - datetime.timedelta(days=120)
        for num, plan in FEE_PLAN.items():
            student = self.students[num]
            k = 0
            for count, mode in plan:
                for _ in range(count):
                    k += 1
                    paid_on = base + datetime.timedelta(days=12 * k + num)
                    if mode == 'STRIPE':
                        installment = student.payments.filter(Fee_Status='UNPAID').order_by('Installment_Number').first()
                        sp = StripePayment.objects.create(
                            student=student, amount=installment.Amount_Due, semester=installment.Fee_Type,
                            stripe_payment_intent_id=f'pi_test_demo_{student.Registration_Number}_{k}')
                        payment = sp.complete_payment()   # the real Stripe success path
                        Payment.objects.filter(pk=payment.pk).update(Payment_Date=paid_on)
                    else:
                        installment = student.payments.filter(Fee_Status='UNPAID').order_by('Installment_Number').first()
                        installment.Amount_Paid = installment.Amount_Due
                        installment.Fee_Status = 'PAID'
                        installment.Payment_Mode = mode
                        installment.Payment_Date = paid_on
                        installment.Voucher_No = f'VCH-{mode}-{student.Registration_Number}-{installment.Installment_Number}'
                        installment.save()  # updates the student's totals and fee_status
            student.refresh_from_db()

        # An abandoned Stripe checkout and fee reminders for students who haven't paid.
        StripePayment.objects.create(student=self.students[7], amount=self.students[7].room_price,
                                     semester='Fall-' + str(self.today.year), status='PENDING',
                                     stripe_payment_intent_id='pi_test_demo_pending_007')
        for num in (7, 8, 9, 10):
            s = self.students[num]
            FeeReminder.objects.create(
                student=s, due_date=self.today + datetime.timedelta(days=10),
                reminder_message=f'Dear {s.F_Name}, your first-semester hostel fee of Rs. {s.room_price:,.0f} is due.',
                sent_date=self.today, is_sent=True)

    def seed_mess(self):
        for offset in range(-7, 7):
            day = self.today + datetime.timedelta(days=offset)
            for meal, dish, price in MEALS:
                MessMenu.objects.create(date=day, meal_time=meal, dish_name=dish, price=price)

        prices = {meal: price for meal, _, price in MEALS}
        for num in (1, 2, 3, 4, 5):
            s = self.students[num]
            MessMembership.objects.create(
                student=s, start_date=self.today - datetime.timedelta(days=20),
                end_date=self.today + datetime.timedelta(days=160), department=s.Department,
                is_active=True, approved=True, status='Approved')
        # One application waiting for approval, one rejected.
        MessMembership.objects.create(student=self.students[6], start_date=self.today,
                                      end_date=self.today + datetime.timedelta(days=180),
                                      department='Computer Science', status='Pending')
        MessMembership.objects.create(student=self.students[9], start_date=self.today,
                                      end_date=self.today + datetime.timedelta(days=180),
                                      department='Computer Science', status='Rejected')

        # bulk_create skips MessAttendance.save(), whose 5-day hook would try to call Stripe.
        rows = []
        for num, days in MESS_DAYS.items():
            meals = [m for m, _, _ in MEALS] if num == 1 else [MessMenu.BREAKFAST, MessMenu.LUNCH, MessMenu.DINNER]
            for d in range(1, days + 1):
                date = self.today - datetime.timedelta(days=d)
                for meal in meals:
                    rows.append(MessAttendance(student=self.students[num], date=date, meal_time=meal,
                                               is_present=True, price_charged=prices[meal]))
            # one skipped evening-tea row so "absent" shows up too
            if num != 1:
                rows.append(MessAttendance(student=self.students[num], date=self.today - datetime.timedelta(days=1),
                                           meal_time=MessMenu.EVENING_TEA, is_present=False, price_charged=0))
        MessAttendance.objects.bulk_create(rows)

        # A monthly bill per member per month attended.
        for num in MESS_DAYS:
            s = self.students[num]
            months = {}
            for a in MessAttendance.objects.filter(student=s, is_present=True):
                months.setdefault((a.date.year, a.date.month), []).append(a)
            for (year, month), atts in months.items():
                MessBill.objects.create(student=s, bill_date=max(a.date for a in atts),
                                        bill_month=datetime.date(year, month, 1).strftime('%B'), bill_year=year,
                                        total_amount=sum(a.price_charged for a in atts), paid_status=False)

        # Student 1 has passed the 5-day rule and sent a payment request that is waiting.
        s1 = self.students[1]
        bills = MessBill.objects.filter(student=s1, paid_status=False)
        req = MessPaymentRequest.objects.create(
            student=s1, amount=sum(b.total_amount for b in bills), payment_method='BANK',
            transaction_id='HBL-TXN-884213', status='PENDING', milestone_days=MESS_DAYS[1],
            request_date=self.now - datetime.timedelta(hours=3))
        req.bills.set(bills)

    def seed_complaints(self):
        data = [
            (2, 'Maintenance', 'The ceiling fan in room A-103 makes a loud noise and stops after a few minutes.', False),
            (5, 'Mess', 'Dinner was served cold two nights in a row. Please check the serving time.', False),
            (8, 'Cleanliness', 'Washrooms on the first floor of Hostel B are not cleaned in the morning.', True),
            (4, 'Technical', 'Wi-Fi in Hostel A disconnects every evening between 8 and 11 PM.', True),
        ]
        for num, ctype, text, read in data:
            Complaint.objects.create(Student_ID=self.students[num], Admin_ID=self.admin_row,
                                     Complaint_Type=ctype, Complaint_Description=text, is_read=read)

    def seed_notices(self):
        end_of_day = lambda d: timezone.make_aware(datetime.datetime.combine(d, datetime.time(23, 59)))
        data = [
            ('Mid-term exam timings: quiet hours extended',
             'Quiet hours are 10 PM to 7 AM during the mid-term exams. Common rooms close at 11 PM.', 14),
            ('Hostel fee deadline for Fall semester',
             'Please clear the Fall semester hostel fee by the due date to avoid a late fine. Pay online with Stripe or at the bank.', 10),
            ('Water tank cleaning on Sunday',
             'Water supply in Hostel A and Hostel B will be off on Sunday from 9 AM to 1 PM for tank cleaning.', 5),
            ('Eid holidays: hostel closing schedule',
             'Hostels closed for the Eid break. This notice has expired and should not appear on student dashboards.', -3),
        ]
        for title, content, days in data:
            n = NoticeBoard.objects.create(Title=title, Content=content, Admin_ID=self.admin_row,
                                           Expiry_Date=end_of_day(self.today + datetime.timedelta(days=days)),
                                           Is_Active=True)
        # the expired one is also switched off
        n.Is_Active = False
        n.save(update_fields=['Is_Active'])

    def seed_visitors(self):
        data = [
            (3, 'Nadeem Ahmed', '+92-300-5550101', '17301-1234567-1', 'Father visiting, bringing winter clothes', 'PENDING', False),
            (2, 'Imran Khan', '+92-333-5550102', '16101-7654321-3', 'Parent meeting with the warden', 'APPROVED', True),
            (9, 'Faraz Ali', '+92-345-5550103', '17201-1122334-5', 'Friend visit, late evening', 'REJECTED', True),
        ]
        for num, name, phone, cnic, purpose, status, read in data:
            s = self.students[num]
            v = Visitor.objects.create(name=name, contact_info=phone, student=s, Visitor_ID_Proof=cnic,
                                       purpose_of_visit=purpose, visit_date=self.now + datetime.timedelta(days=1))
            vr = VisitorRequest.objects.create(student=s, visitor=v, status=status, is_read=read)
            if status == 'APPROVED':
                vr.time_in = self.now - datetime.timedelta(hours=5)
                vr.time_out = self.now - datetime.timedelta(hours=3)
                vr.save(update_fields=['time_in', 'time_out'])

    def seed_disciplinary(self):
        w1 = self.users['warden1']
        fine = ShowcaseNotice.objects.create(
            title='Fine: damage to room furniture', notice_type='damage', created_by=w1,
            description='A study chair in your room was found broken during inspection. A fine has been charged.',
            fine_amount=Decimal('1500'), due_date=self.today + datetime.timedelta(days=7))
        warning = ShowcaseNotice.objects.create(
            title='Warning: noise after quiet hours', notice_type='noise', created_by=w1,
            description='Loud music was reported from your room after 11 PM. Please respect quiet hours.')
        link = StudentShowcaseNotice.objects.create
        link(student=self.students[4], notice=fine, read=True, read_date=self.now - datetime.timedelta(days=1))
        link(student=self.students[7], notice=fine, read=False)
        link(student=self.students[5], notice=warning, read=False)
        link(student=self.students[6], notice=warning, read=True, read_date=self.now - datetime.timedelta(hours=6))

    def seed_logs(self):
        owner, ua = self.users['owner'], self.users['uadmin']
        AuditLog.objects.create(actor=owner, action='seed_demo_data',
                                details='Demo data seeded with manage.py seed_demo_data')
        for username, role in (('uadmin', roles.UNIVERSITY_ADMIN), ('warden1', roles.WARDEN), ('warden2', roles.WARDEN)):
            AuditLog.objects.create(actor=owner, action='role_change', target_user=self.users[username],
                                    details=f'role set to {roles.role_label(role)}')
        AuditLog.objects.create(actor=ua, action='student_admission', target_user=self.users['student1'],
                                details='admitted FA21-BCS-001 to Hostel A, room A-101')
        AuditLog.objects.create(actor=self.users['warden1'], action='disciplinary_notice',
                                details='notice to 2 student(s)')

        # Rows for the Email log page only. Nothing is actually sent.
        backend = 'seed (not sent)'
        s1 = self.students[1]
        emails = [
            ('registration', email_for('student1'), 'Welcome to UniAdmin',
             'Your Student account has been created.', self.users['student1']),
            ('room_allocation', email_for('student1'), 'Room allocated: A-101, Hostel A',
             'You have been allocated room A-101 in Hostel A.', self.users['student1']),
            ('fee_payment', email_for('student1'), 'Fee payment received',
             f'We received Rs. {s1.room_price:,.0f} for Fall-{self.today.year}.', self.users['student1']),
            ('complaint', email_for('warden1'), 'New complaint from Sara Khan',
             'Maintenance: ceiling fan in A-103.', self.users['warden1']),
            ('mess_payment_request', email_for('uadmin'), 'Mess payment request from Ali Raza',
             'A mess payment request is waiting for approval.', ua),
        ]
        for event, to, subject, body, user in emails:
            NotificationLog.objects.create(event=event, recipients=to, subject=subject, body=body,
                                           status=NotificationLog.STATUS_SENT, backend=backend, related_user=user)

    # ------------------------------------------------------------------ verification

    def verify_and_report(self):
        rows, problems = [], []
        order = ['owner', 'uadmin', 'warden1', 'warden2'] + [f'student{i}' for i in range(1, 11)]
        for username in order:
            user = User.objects.get(username=username)
            if not user.check_password(DEMO_PASSWORD):
                problems.append(f'{username}: check_password failed')
            role = roles.get_user_role(user)
            student = Student.objects.filter(user=user).select_related('Hostel_ID', 'Room_ID').first()
            if student:
                link = (f"{student.Registration_Number} / {student.Hostel_ID.Hostel_Name} / "
                        f"{student.Room_ID.Room_No} / {student.fee_status}")
            elif role == roles.WARDEN:
                hostels = Profile.objects.get(user=user).assigned_hostels.values_list('Hostel_Name', flat=True)
                link = 'assigned: ' + ', '.join(hostels)
            else:
                link = '-'
            rows.append((roles.role_label(role), username, user.email, DEMO_PASSWORD,
                         f"staff={'Y' if user.is_staff else 'N'} super={'Y' if user.is_superuser else 'N'}", link))

        for username in ('owner', 'uadmin', 'warden1', 'student1'):
            if authenticate(username=username, password=DEMO_PASSWORD) is None:
                problems.append(f'{username}: authenticate() failed')

        widths = [max(len(str(r[i])) for r in rows + [self.HEADER]) for i in range(len(self.HEADER))]
        line = lambda r: '  '.join(str(c).ljust(w) for c, w in zip(r, widths))
        self.stdout.write('')
        self.stdout.write(self.style.MIGRATE_HEADING(line(self.HEADER)))
        for r in rows:
            self.stdout.write(line(r))

        self.stdout.write('')
        self.stdout.write('Rooms: ' + ', '.join(
            f'{r.Room_No} {r.Students_Alloted}/{r.Capacity}' for r in Room.objects.order_by('Room_No')))
        counts = {
            'installments': Payment.objects.count(),
            'paid installments': Payment.objects.filter(Fee_Status='PAID').count(),
            'stripe payments': StripePayment.objects.count(),
            'mess menu items': MessMenu.objects.count(),
            'mess attendance rows': MessAttendance.objects.count(),
            'mess payment requests': MessPaymentRequest.objects.count(),
            'complaints': Complaint.objects.count(),
            'notices': NoticeBoard.objects.count(),
            'visitor requests': VisitorRequest.objects.count(),
            'disciplinary notices': ShowcaseNotice.objects.count(),
            'audit log rows': AuditLog.objects.count(),
            'email log rows': NotificationLog.objects.count(),
        }
        self.stdout.write(' | '.join(f'{k}: {v}' for k, v in counts.items()))

        if problems:
            raise CommandError('Verification failed:\n  ' + '\n  '.join(problems))
        self.stdout.write(self.style.SUCCESS(
            f'\nDone. check_password() OK for all {len(rows)} accounts; '
            'authenticate() OK for owner, uadmin, warden1, student1.'))

    HEADER = ('Role', 'Username', 'Email', 'Password', 'Flags', 'Student / Hostel / Room / Fees')

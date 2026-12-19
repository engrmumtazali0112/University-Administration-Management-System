"""
Central email notifications for UniAdmin.

Every email in the app goes through send_notification(), which
  * sends with Django's configured EMAIL_BACKEND (SMTP when credentials are set,
    otherwise the console backend prints the email in the runserver window),
  * records the email in NotificationLog, so it can be checked from the
    Platform Owner's "Email log" page even without a real mail server,
  * never breaks the page that triggered it (unless fail_silently=False).

The notify_* helpers below are the triggers used by the views.
"""
import logging
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.contrib.auth.models import User
from django.core.mail import send_mail

from hostel import roles
from hostel.utils import portal_notifications as portal

logger = logging.getLogger(__name__)

SIGNATURE = "\n\n- University Administration Management System (UniAdmin)"


def _clean_recipients(recipients):
    seen, result = set(), []
    for address in recipients or []:
        address = (address or '').strip()
        if address and '@' in address and address.lower() not in seen:
            seen.add(address.lower())
            result.append(address)
    return result


def send_notification(event, subject, body, recipients, *, related_user=None, fail_silently=True):
    """Send one email and log it. Returns True when the backend accepted it."""
    from hostel.models import NotificationLog

    to = _clean_recipients(recipients)
    if not to:
        logger.info("Email '%s' skipped: no recipient address", event)
        return False

    backend = getattr(settings, 'EMAIL_BACKEND', '')
    status, error = NotificationLog.STATUS_SENT, ''
    try:
        send_mail(f"[UniAdmin] {subject}", body + SIGNATURE, settings.DEFAULT_FROM_EMAIL, to, fail_silently=False)
    except Exception as exc:  # SMTP down, bad credentials, ...
        status, error = NotificationLog.STATUS_FAILED, str(exc)
        logger.exception("Email '%s' to %s failed", event, to)

    try:
        NotificationLog.objects.create(
            event=event,
            recipients=', '.join(to),
            subject=subject[:255],
            body=body,
            status=status,
            backend=backend.rsplit('.', 1)[-1][:100],
            error=error,
            related_user=related_user,
        )
    except Exception:  # pragma: no cover
        logger.exception("Could not write NotificationLog for '%s'", event)

    if status == NotificationLog.STATUS_FAILED:
        portal.email_failed(event, to, error)

    if status == NotificationLog.STATUS_FAILED and not fail_silently:
        raise RuntimeError(error)
    return status == NotificationLog.STATUS_SENT


# ---------------------------------------------------------------- recipients

def owner_recipients():
    """PLATFORM_OWNER_EMAIL from settings (comma-separated) plus every active superuser's email."""
    configured = [e for e in (getattr(settings, 'PLATFORM_OWNER_EMAIL', '') or '').split(',')]
    superusers = list(User.objects.filter(is_superuser=True, is_active=True).exclude(email='')
                      .values_list('email', flat=True))
    return _clean_recipients(configured + superusers)


def role_recipients(role, hostel_id=None):
    """Emails of active users with a role. For Wardens, those assigned to hostel_id first,
    then any Warden, then University Admins, so an event is never silently dropped."""
    from hostel.models import Profile

    base = Profile.objects.filter(role=role, user__is_active=True).exclude(user__email='')
    if role == roles.WARDEN:
        if hostel_id:
            assigned = list(base.filter(assigned_hostels=hostel_id).values_list('user__email', flat=True))
            if assigned:
                return _clean_recipients(assigned)
        wardens = list(base.values_list('user__email', flat=True))
        return _clean_recipients(wardens) or role_recipients(roles.UNIVERSITY_ADMIN)
    emails = list(base.values_list('user__email', flat=True))
    if role == roles.UNIVERSITY_ADMIN and not emails:
        # Accounts from before roles existed.
        emails = list(User.objects.filter(is_staff=True, is_superuser=False, is_active=True)
                      .exclude(email='').values_list('email', flat=True))
    return _clean_recipients(emails)


def _student_email(student):
    return [student.user.email] if student is not None and student.user_id and student.user.email else []


def _student_name(student):
    return f"{student.F_Name} {student.L_Name}".strip() or (student.user.username if student.user_id else 'Student')


def _hostel_name(student):
    return student.Hostel_ID.Hostel_Name if student.Hostel_ID_id else 'Not assigned'


def _money(value):
    try:
        return f"Rs. {Decimal(value):,.2f}"
    except (InvalidOperation, TypeError, ValueError):
        return str(value)


# ---------------------------------------------------------------- registration and accounts

def notify_welcome(user, role, pending_approval=False):
    """Welcome email to a user whose account is ready (or waiting for approval)."""
    label = roles.role_label(role)
    name = user.get_full_name() or user.username
    if pending_approval:
        welcome = (f"Hello {name},\n\nThanks for registering as {label}. Your account is waiting for "
                   f"approval by the Platform Owner. You'll be able to sign in once it is approved.\n\n"
                   f"Username: {user.username}")
    else:
        welcome = (f"Hello {name},\n\nWelcome to UniAdmin. Your {label} account is ready.\n\n"
                   f"Username: {user.username}\nSign in and choose the {label} tab.")
    send_notification('welcome', f"Welcome to UniAdmin ({label})", welcome, [user.email], related_user=user)


def notify_registration(user, role, pending_approval=False, verification_pending=False):
    """Alert the Platform Owner about a new account. The new user gets a welcome email now,
    or, when their email still has to be verified, after they open the verification link
    (the verification email itself is sent by hostel.utils.verification)."""
    label = roles.role_label(role)
    name = user.get_full_name() or user.username
    if not verification_pending:
        notify_welcome(user, role, pending_approval=pending_approval)

    if verification_pending:
        status = 'email not verified yet' + (', then waiting for approval' if pending_approval else '')
    else:
        status = 'waiting for approval' if pending_approval else 'active'
    send_notification(
        'new_registration',
        f"New {label} registration: {user.username}",
        (f"A new account registered on UniAdmin.\n\nName: {name}\nUsername: {user.username}\n"
         f"Email: {user.email}\nRole: {label}\nStatus: {status}"),
        owner_recipients(),
        related_user=user,
    )
    portal.registration(user, role, pending_approval=pending_approval)


def notify_role_change(actor, target, old_role, new_role):
    send_notification(
        'role_change',
        f"Role changed for {target.username}",
        (f"{actor.username if actor else 'System'} changed the role of {target.username} "
         f"from {roles.role_label(old_role)} to {roles.role_label(new_role)}."),
        owner_recipients(),
        related_user=target,
    )
    send_notification(
        'role_change_user',
        "Your UniAdmin role has changed",
        (f"Hello {target.get_full_name() or target.username},\n\nYour account role is now "
         f"{roles.role_label(new_role)}. Please sign in again using the {roles.role_label(new_role)} tab."),
        [target.email],
        related_user=target,
    )
    portal.role_change(actor, target, old_role, new_role)


def notify_account_status(target, active, actor=None):
    if active:
        body = (f"Hello {target.get_full_name() or target.username},\n\nYour UniAdmin account has been "
                f"approved and activated. You can sign in now.")
        subject = "Your UniAdmin account is active"
    else:
        body = (f"Hello {target.get_full_name() or target.username},\n\nYour UniAdmin account has been "
                f"deactivated. Contact the administration office if you think this is a mistake.")
        subject = "Your UniAdmin account was deactivated"
    send_notification('account_status', subject, body, [target.email], related_user=target)
    portal.account_status(target, active, actor=actor)


# ---------------------------------------------------------------- admissions and rooms

def notify_student_admission(student, actor=None):
    room = student.Room_ID
    room_text = f"Room {room.Room_No} ({room.Room_Type})" if room else "No room yet"
    send_notification(
        'student_admission',
        f"New student admitted: {_student_name(student)}",
        (f"A student was admitted.\n\nName: {_student_name(student)}\n"
         f"Registration no.: {student.Registration_Number}\nHostel: {_hostel_name(student)}\n"
         f"{room_text}\nAdded by: {actor.username if actor else 'system'}"),
        role_recipients(roles.UNIVERSITY_ADMIN),
        related_user=student.user if student.user_id else None,
    )
    send_notification(
        'student_welcome',
        "Your hostel admission is confirmed",
        (f"Hello {_student_name(student)},\n\nYour admission is confirmed.\nHostel: {_hostel_name(student)}\n"
         f"{room_text}\n\nSign in to UniAdmin on the Student tab to see your fee installments."),
        _student_email(student),
        related_user=student.user if student.user_id else None,
    )
    portal.student_admission(student, actor=actor)


def notify_room_allocation(student, actor=None, previous_room=None):
    room = student.Room_ID
    if room is None:
        return
    body = (f"Room allocation updated.\n\nStudent: {_student_name(student)} ({student.Registration_Number})\n"
            f"Hostel: {_hostel_name(student)}\nRoom: {room.Room_No} ({room.Room_Type})\n"
            f"Changed by: {actor.username if actor else 'system'}")
    send_notification('room_allocation', f"Room allocated: {_student_name(student)}", body,
                      role_recipients(roles.UNIVERSITY_ADMIN),
                      related_user=student.user if student.user_id else None)
    send_notification('room_allocation_student', "Your room allocation",
                      f"Hello {_student_name(student)},\n\nYou have been allocated room {room.Room_No} "
                      f"({room.Room_Type}) in {_hostel_name(student)}.",
                      _student_email(student), related_user=student.user if student.user_id else None)
    portal.room_allocation(student, actor=actor, previous_room=previous_room)


def notify_room_unassigned(student, room, actor=None):
    """Email the student and the admins that a room allocation was removed, plus bell alerts."""
    if room is None:
        return
    hostel = room.Hostel_ID.Hostel_Name if room.Hostel_ID_id else 'no hostel'
    send_notification('room_unassigned', f"Room allocation removed: {_student_name(student)}",
                      (f"Room allocation removed.\n\nStudent: {_student_name(student)} ({student.Registration_Number})\n"
                       f"Hostel: {hostel}\nRoom: {room.Room_No} ({room.Room_Type})\n"
                       f"Changed by: {actor.username if actor else 'system'}"),
                      role_recipients(roles.UNIVERSITY_ADMIN),
                      related_user=student.user if student.user_id else None)
    send_notification('room_unassigned_student', "Your room allocation was removed",
                      f"Hello {_student_name(student)},\n\nYour allocation to room {room.Room_No} in {hostel} "
                      "has been removed. Please contact your warden if you have questions.",
                      _student_email(student), related_user=student.user if student.user_id else None)
    portal.room_unassigned(student, room, actor=actor)


# ---------------------------------------------------------------- fees and Stripe

def notify_fee_payment(student, amount, receipt_number='', semester='', voucher_no='', method='Stripe'):
    """Student confirmation + University Admin alert. Large payments also alert the Platform Owner."""
    details = (f"Student: {_student_name(student)} ({student.Registration_Number})\n"
               f"Amount: {_money(amount)}\nSemester / installment: {semester or '-'}\n"
               f"Receipt no.: {receipt_number or '-'}\nVoucher no.: {voucher_no or '-'}\nMethod: {method}")
    user = student.user if student.user_id else None
    send_notification('fee_payment_student', "Fee payment received",
                      f"Hello {_student_name(student)},\n\nWe received your hostel fee payment.\n\n{details}",
                      _student_email(student), related_user=user)
    send_notification('fee_payment_admin', f"Fee payment completed: {_student_name(student)}",
                      f"A hostel fee payment was completed.\n\n{details}",
                      role_recipients(roles.UNIVERSITY_ADMIN), related_user=user)

    threshold = Decimal(str(getattr(settings, 'LARGE_PAYMENT_THRESHOLD', 50000)))
    try:
        is_large = Decimal(str(amount)) >= threshold
    except (InvalidOperation, TypeError, ValueError):
        is_large = False
    portal.fee_payment(student, amount, method=method, is_large=is_large)
    if is_large:
        send_notification('large_payment', f"Large payment received: {_money(amount)}",
                          f"A payment at or above {_money(threshold)} was received.\n\n{details}",
                          owner_recipients(), related_user=user)


def notify_webhook_failure(reason, payload_hint=''):
    send_notification('stripe_webhook_failure', "Stripe webhook failed",
                      f"A Stripe webhook could not be processed.\n\nReason: {reason}\n{payload_hint}",
                      owner_recipients())
    portal.webhook_failure(reason)


def notify_mess_payment_request(payment_request):
    student = payment_request.student
    send_notification(
        'mess_payment_request',
        f"Mess payment request from {_student_name(student)}",
        (f"A mess payment request is waiting for review.\n\nStudent: {_student_name(student)} "
         f"({student.Registration_Number})\nAmount: {_money(payment_request.amount)}\n"
         f"Method: {payment_request.payment_method}\nTransaction ID: {payment_request.transaction_id or '-'}"),
        role_recipients(roles.UNIVERSITY_ADMIN),
        related_user=student.user if student.user_id else None,
    )
    portal.mess_payment_request(payment_request)


# ---------------------------------------------------------------- warden queue

def notify_complaint(complaint):
    student = complaint.Student_ID
    send_notification(
        'complaint_filed',
        f"New complaint: {complaint.Complaint_Type}",
        (f"A new complaint was filed.\n\nStudent: {_student_name(student)} ({student.Registration_Number})\n"
         f"Hostel: {_hostel_name(student)}\nType: {complaint.Complaint_Type}\n\n{complaint.Complaint_Description}"),
        role_recipients(roles.WARDEN, student.Hostel_ID_id),
        related_user=student.user if student.user_id else None,
    )
    portal.complaint_filed(complaint)


def notify_visitor_request(visitor_request):
    student = visitor_request.student
    send_notification(
        'visitor_request',
        f"Visitor request pending: {visitor_request.visitor.name}",
        (f"A visitor request is waiting for approval.\n\nStudent: {_student_name(student)} "
         f"({student.Registration_Number})\nHostel: {_hostel_name(student)}\n"
         f"Visitor: {visitor_request.visitor.name}\nPurpose: {visitor_request.visitor.purpose_of_visit}\n"
         f"Time in: {visitor_request.time_in or '-'}\nTime out: {visitor_request.time_out or '-'}"),
        role_recipients(roles.WARDEN, student.Hostel_ID_id),
        related_user=student.user if student.user_id else None,
    )
    portal.visitor_request(visitor_request)


def notify_visitor_decision(visitor_request):
    student = visitor_request.student
    status = (visitor_request.status or '').upper()
    if status not in ('APPROVED', 'REJECTED'):
        return
    send_notification(
        'visitor_decision',
        f"Visitor request {status.lower()}",
        (f"Hello {_student_name(student)},\n\nYour visitor request for {visitor_request.visitor.name} "
         f"was {status.lower()}."),
        _student_email(student),
        related_user=student.user if student.user_id else None,
    )
    portal.visitor_decision(visitor_request)


def notify_mess_application(student):
    send_notification(
        'mess_application',
        f"Mess membership application: {_student_name(student)}",
        (f"A mess membership application is waiting for approval.\n\nStudent: {_student_name(student)} "
         f"({student.Registration_Number})\nHostel: {_hostel_name(student)}"),
        role_recipients(roles.WARDEN, student.Hostel_ID_id),
        related_user=student.user if student.user_id else None,
    )
    portal.mess_application(student)


def notify_mess_decision(membership, approved):
    student = membership.student
    word = 'approved' if approved else 'rejected'
    send_notification(
        'mess_decision',
        f"Mess membership {word}",
        f"Hello {_student_name(student)},\n\nYour mess membership application was {word}.",
        _student_email(student),
        related_user=student.user if student.user_id else None,
    )
    portal.mess_decision(membership, approved)


def notify_disciplinary_notice(notice, students):
    for student in students:
        fine = f"\nFine: {_money(notice.fine_amount)}" if notice.fine_amount else ''
        due = f"\nDue date: {notice.due_date}" if notice.due_date else ''
        send_notification(
            'disciplinary_notice',
            f"Disciplinary notice: {notice.title or notice.get_notice_type_display()}",
            (f"Hello {_student_name(student)},\n\nA disciplinary notice was issued to you.\n\n"
             f"Type: {notice.get_notice_type_display()}{fine}{due}\n\n{notice.description}\n\n"
             f"Sign in to UniAdmin to view it under Disciplinary Notices."),
            _student_email(student),
            related_user=student.user if student.user_id else None,
        )

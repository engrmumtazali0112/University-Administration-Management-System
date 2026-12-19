"""
In-app (header bell) notifications for the four UniAdmin portals.

notify_portal() is the single entry point. It turns an audience into recipients:

    recipients=[user, ...]          specific people (e.g. the student a decision is about)
    role=roles.WARDEN, hostel_id=3  every active Warden assigned to hostel 3
                                    (all Wardens when nobody is assigned to it yet)
    role=roles.UNIVERSITY_ADMIN     every active University Admin
    role=roles.PLATFORM_OWNER       every active Platform Owner (superuser)
    role=roles.STUDENT / 'ALL'      every active student / every active user

and stores one PortalNotification per recipient, so read state is per person and a
user only ever sees their own rows (no cross-role leaks). It never raises: a failed
notification must not break the page that triggered it.

The event helpers below are called from hostel/utils/email.py (next to the email for
the same event) and from a few views. Messages are one clear sentence.
"""
import logging
from decimal import Decimal, InvalidOperation

from django.contrib.auth.models import User
from django.db.models import Q
from django.urls import NoReverseMatch, reverse

from hostel import roles

logger = logging.getLogger(__name__)

ALL = 'ALL'


def _model():
    from hostel.models import PortalNotification
    return PortalNotification


# ---------------------------------------------------------------- audience

def users_for_role(role, hostel_id=None):
    """Active users who hold `role`. For Wardens with a hostel, only those assigned to it,
    falling back to every Warden so a hostel without a warden doesn't drop the event."""
    active = User.objects.filter(is_active=True)
    if role == roles.PLATFORM_OWNER:
        return active.filter(is_superuser=True)
    if role == roles.UNIVERSITY_ADMIN:
        legacy = Q(is_staff=True) & (Q(profile__isnull=True) | Q(profile__role=''))
        return active.filter(is_superuser=False).filter(Q(profile__role=roles.UNIVERSITY_ADMIN) | legacy).distinct()
    if role == roles.WARDEN:
        wardens = active.filter(is_superuser=False, profile__role=roles.WARDEN)
        if hostel_id:
            assigned = wardens.filter(profile__assigned_hostels=hostel_id).distinct()
            if assigned.exists():
                return assigned
        return wardens.distinct()
    if role == roles.STUDENT:
        return active.filter(is_superuser=False).filter(
            Q(profile__role=roles.STUDENT) | Q(student__isnull=False)).distinct()
    if role == ALL:
        return active
    return User.objects.none()


def _url(name, *args):
    try:
        return reverse(name, args=args)
    except NoReverseMatch:
        return ''


def notify_portal(*, module, title, message, recipients=None, role=None, hostel_id=None, url='',
                  level='info', actor=None, exclude_actor=True, send_email=False, audit_action=None):
    """Create notifications. Returns how many were created (0 on any error)."""
    PortalNotification = _model()
    try:
        people = {}
        for user in recipients or []:
            if user is not None and getattr(user, 'pk', None) and user.is_active:
                people[user.pk] = user
        if role:
            for user in users_for_role(role, hostel_id):
                people.setdefault(user.pk, user)
        if exclude_actor and actor is not None and getattr(actor, 'pk', None):
            people.pop(actor.pk, None)
        if not people:
            return 0

        target_role = role or _single_role(people.values())
        rows = [
            PortalNotification(
                recipient=user, target_role=target_role, portal_module=module, level=level,
                title=title[:120], message=message[:300], url=url or '',
                actor=actor if getattr(actor, 'pk', None) else None,
            )
            for user in people.values()
        ]
        PortalNotification.objects.bulk_create(rows)

        if send_email:
            from hostel.utils.email import send_notification
            send_notification(f'portal_{module.lower()}', title, message,
                              [u.email for u in people.values()], related_user=None)
        if audit_action:
            from hostel.models import AuditLog
            AuditLog.objects.create(actor=actor if getattr(actor, 'pk', None) else None,
                                    action=audit_action[:50], details=f"{title}: {message}"[:1000])
        return len(rows)
    except Exception:  # pragma: no cover - never break the caller
        logger.exception("Portal notification '%s' failed", title)
        return 0


def _single_role(users):
    found = {roles.get_user_role(u) for u in users}
    return found.pop() if len(found) == 1 and None not in found else ALL


# ---------------------------------------------------------------- formatting

def _name(user):
    return (user.get_full_name() or user.username) if user else 'System'


def _student_name(student):
    return f"{student.F_Name} {student.L_Name}".strip() or (student.user.username if student.user_id else 'Student')


def _student_user(student):
    return [student.user] if student is not None and student.user_id else []


def _money(value):
    try:
        return f"Rs. {Decimal(value):,.0f}"
    except (InvalidOperation, TypeError, ValueError):
        return str(value)


def _hostel_name(student):
    return student.Hostel_ID.Hostel_Name if student.Hostel_ID_id else 'no hostel'


def _m():
    """The model, imported lazily (this module is imported while apps load)."""
    return _model()


# ---------------------------------------------------------------- users and roles (Platform Owner)

def registration(user, role, pending_approval=False):
    P = _m()
    label = roles.role_label(role)
    suffix = ' and is waiting for your approval' if pending_approval else ''
    notify_portal(role=roles.PLATFORM_OWNER, module=P.MODULE_USERS, level=P.LEVEL_INFO,
                  title=f"New {label} account",
                  message=f"{_name(user)} ({user.username}) registered as {label}{suffix}.",
                  url=_url('platform_owner_users'), actor=user)
    if role == roles.WARDEN:
        notify_portal(role=roles.UNIVERSITY_ADMIN, module=P.MODULE_USERS, level=P.LEVEL_INFO,
                      title="New warden registered",
                      message=f"{_name(user)} registered as a Warden and needs a residence assigned.",
                      url=_url('manage_wardens'), actor=user)


def role_change(actor, target, old_role, new_role):
    P = _m()
    notify_portal(role=roles.PLATFORM_OWNER, module=P.MODULE_USERS, level=P.LEVEL_WARNING,
                  title="Role changed",
                  message=(f"{_name(actor)} changed {target.username} from {roles.role_label(old_role)} "
                           f"to {roles.role_label(new_role)}."),
                  url=_url('platform_owner_users'), actor=actor)
    notify_portal(recipients=[target], module=P.MODULE_USERS, level=P.LEVEL_INFO,
                  title="Your role changed",
                  message=f"Your account is now {roles.role_label(new_role)}.", actor=actor)


def account_status(target, active, actor=None):
    P = _m()
    word = 'activated' if active else 'deactivated'
    notify_portal(role=roles.PLATFORM_OWNER, module=P.MODULE_USERS,
                  level=P.LEVEL_SUCCESS if active else P.LEVEL_DANGER,
                  title=f"Account {word}",
                  message=f"{_name(actor)} {word} the account {target.username}.",
                  url=_url('platform_owner_users'), actor=actor)
    if active:
        notify_portal(recipients=[target], module=P.MODULE_USERS, level=P.LEVEL_SUCCESS,
                      title="Account activated", message="Your UniAdmin account is active.", actor=actor)


def student_removed(student, actor=None):
    P = _m()
    text = f"{_name(actor)} removed student {_student_name(student)} ({student.Registration_Number})."
    for role in (roles.PLATFORM_OWNER, roles.UNIVERSITY_ADMIN):
        notify_portal(role=role, module=P.MODULE_USERS, level=P.LEVEL_DANGER, title="Student removed",
                      message=text, url=_url('list_students'), actor=actor)


def email_failed(event, recipients, error):
    P = _m()
    notify_portal(role=roles.PLATFORM_OWNER, module=P.MODULE_SYSTEM, level=P.LEVEL_DANGER,
                  title="Email delivery failed",
                  message=f"The '{event}' email to {', '.join(recipients)[:80]} could not be sent.",
                  url=_url('platform_owner_audit_log'))


def webhook_failure(reason):
    P = _m()
    notify_portal(role=roles.PLATFORM_OWNER, module=P.MODULE_SYSTEM, level=P.LEVEL_DANGER,
                  title="Stripe webhook failed", message=f"A Stripe webhook could not be processed: {reason}",
                  url=_url('platform_owner_audit_log'))


def export(kind, actor=None):
    P = _m()
    text = f"{_name(actor)} exported {kind}."
    notify_portal(role=roles.PLATFORM_OWNER, module=P.MODULE_EXPORTS, level=P.LEVEL_INFO,
                  title="Data exported", message=text, url=_url('platform_owner_audit_log'), actor=actor)
    if kind.lower().startswith('student'):
        notify_portal(role=roles.UNIVERSITY_ADMIN, module=P.MODULE_EXPORTS, level=P.LEVEL_INFO,
                      title="Data exported", message=text, url=_url('list_students'), actor=actor)


# ---------------------------------------------------------------- admissions, hostels and rooms

def student_admission(student, actor=None):
    P = _m()
    notify_portal(role=roles.UNIVERSITY_ADMIN, module=P.MODULE_ADMISSIONS, level=P.LEVEL_SUCCESS,
                  title="New student admitted",
                  message=f"{_student_name(student)} ({student.Registration_Number}) was admitted to {_hostel_name(student)}.",
                  url=_url('view_student', student.pk), actor=actor)
    notify_portal(recipients=_student_user(student), module=P.MODULE_ADMISSIONS, level=P.LEVEL_SUCCESS,
                  title="Admission confirmed",
                  message=f"Your hostel admission to {_hostel_name(student)} is confirmed.",
                  url=_url('student_dashboard'), actor=actor)


def _room_label(room):
    return f"Room {room.Room_No} ({room.Room_Type})"


def _occupancy(room):
    return f"occupancy {room.Students_Alloted}/{room.Capacity}"


def _allocation_staff(text, title, hostel_ids, student, actor, level):
    """Allocation audit for the hostel's Wardens, University Admins and the Platform Owner."""
    P = _m()
    url = _url('assign_hostel')
    url = f"{url}?student={student.pk}&show=all" if url else ''
    # Only the Wardens assigned to these hostels: no fallback to every Warden here, because
    # a student's allocation is private to the residences involved.
    wardens = User.objects.filter(is_active=True, is_superuser=False, profile__role=roles.WARDEN,
                                  profile__assigned_hostels__in=[h for h in hostel_ids if h]).distinct()
    if wardens:
        notify_portal(recipients=list(wardens), module=P.MODULE_HOSTELS, level=level,
                      title=title, message=text, url=url, actor=actor)
    for role in (roles.UNIVERSITY_ADMIN, roles.PLATFORM_OWNER):
        notify_portal(role=role, module=P.MODULE_HOSTELS, level=level, title=title,
                      message=text, url=url, actor=actor)


def room_allocation(student, actor=None, previous_room=None):
    """A student was assigned a room, or moved from previous_room to a new one."""
    P = _m()
    room = student.Room_ID
    if room is None:
        return
    hostel = _hostel_name(student)
    name = _student_name(student)
    moved = previous_room is not None and previous_room.pk != room.pk
    if moved:
        old_hostel = previous_room.Hostel_ID.Hostel_Name if previous_room.Hostel_ID_id else 'no hostel'
        notify_portal(recipients=_student_user(student), module=P.MODULE_HOSTELS, level=P.LEVEL_INFO,
                      title="Room changed",
                      message=(f"You have been moved to {_room_label(room)} in {hostel}. "
                               f"Your previous room {previous_room.Room_No} in {old_hostel} has been freed."),
                      url=_url('student_dashboard'), actor=actor)
        _allocation_staff(
            f"Student {name} moved from Room {previous_room.Room_No} to Room {room.Room_No} in {hostel} "
            f"({_occupancy(room)}).",
            "Student moved to another room", [room.Hostel_ID_id, previous_room.Hostel_ID_id],
            student, actor, P.LEVEL_INFO)
        return
    notify_portal(recipients=_student_user(student), module=P.MODULE_HOSTELS, level=P.LEVEL_SUCCESS,
                  title="Room assigned",
                  message=f"You have been assigned to {_room_label(room)} in {hostel}.",
                  url=_url('student_dashboard'), actor=actor)
    _allocation_staff(f"Student {name} assigned to Room {room.Room_No} in {hostel} ({_occupancy(room)}).",
                      "Student assigned to room", [room.Hostel_ID_id], student, actor, P.LEVEL_SUCCESS)


def room_unassigned(student, room, actor=None):
    """A student's room allocation was removed. `room` is the room they left."""
    P = _m()
    if room is None:
        return
    hostel = room.Hostel_ID.Hostel_Name if room.Hostel_ID_id else 'no hostel'
    notify_portal(recipients=_student_user(student), module=P.MODULE_HOSTELS, level=P.LEVEL_WARNING,
                  title="Room allocation removed",
                  message=(f"Your room allocation (Room {room.Room_No} in {hostel}) has been removed. "
                           "Contact your warden if you think this is a mistake."),
                  url=_url('student_dashboard'), actor=actor)
    _allocation_staff(f"Student {_student_name(student)} removed from Room {room.Room_No} in {hostel} "
                      f"({_occupancy(room)}).",
                      "Student removed from room", [room.Hostel_ID_id], student, actor, P.LEVEL_WARNING)


def hostel_changed(hostel, verb, actor=None):
    """verb: 'added', 'updated' or 'deleted'."""
    P = _m()
    level = P.LEVEL_DANGER if verb == 'deleted' else P.LEVEL_INFO
    text = f"{_name(actor)} {verb} hostel {hostel.Hostel_Name}."
    for role in (roles.PLATFORM_OWNER, roles.UNIVERSITY_ADMIN):
        notify_portal(role=role, module=P.MODULE_HOSTELS, level=level, title=f"Hostel {verb}",
                      message=text, url=_url('list_hostels'), actor=actor)


def room_changed(room, verb, actor=None):
    P = _m()
    hostel = room.Hostel_ID.Hostel_Name if room.Hostel_ID_id else 'no hostel'
    level = P.LEVEL_DANGER if verb == 'deleted' else P.LEVEL_INFO
    text = f"{_name(actor)} {verb} room {room.Room_No} in {hostel}."
    for role in (roles.PLATFORM_OWNER, roles.UNIVERSITY_ADMIN):
        notify_portal(role=role, module=P.MODULE_HOSTELS, level=level, title=f"Room {verb}",
                      message=text, url=_url('list_rooms'), actor=actor)
    notify_portal(role=roles.WARDEN, hostel_id=room.Hostel_ID_id, module=P.MODULE_HOSTELS, level=level,
                  title=f"Room {verb}", message=text, url=_url('list_rooms'), actor=actor)


# ---------------------------------------------------------------- fees and payments

def fee_payment(student, amount, method='Stripe', is_large=False):
    P = _m()
    who = f"{_student_name(student)} ({student.Registration_Number})"
    notify_portal(recipients=_student_user(student), module=P.MODULE_FEES, level=P.LEVEL_SUCCESS,
                  title="Fee payment received",
                  message=f"We received your hostel fee payment of {_money(amount)}.",
                  url=_url('account_book'))
    notify_portal(role=roles.UNIVERSITY_ADMIN, module=P.MODULE_FEES,
                  level=P.LEVEL_WARNING if is_large else P.LEVEL_SUCCESS,
                  title="Large fee payment" if is_large else "Fee payment completed",
                  message=f"{who} paid {_money(amount)} by {method}.",
                  url=_url('fee_management'))
    notify_portal(role=roles.PLATFORM_OWNER, module=P.MODULE_FEES,
                  level=P.LEVEL_WARNING if is_large else P.LEVEL_INFO,
                  title=f"New {method} transaction",
                  message=f"{who} paid {_money(amount)} by {method}.",
                  url=_url('platform_owner_dashboard'))


def fee_reminder(student, actor=None):
    P = _m()
    due = ''
    try:
        remaining = student.calculate_remaining_fee()
        if remaining and Decimal(str(remaining)) > 0:
            due = f" of {_money(remaining)}"
    except Exception:
        pass
    notify_portal(recipients=_student_user(student), module=P.MODULE_FEES, level=P.LEVEL_WARNING,
                  title="Fee due reminder", message=f"Your hostel fee{due} is still due, please pay it soon.",
                  url=_url('add_payment'), actor=actor, exclude_actor=False)


def mess_payment_request(payment_request):
    P = _m()
    student = payment_request.student
    text = f"{_student_name(student)} submitted a mess payment of {_money(payment_request.amount)} for review."
    notify_portal(role=roles.UNIVERSITY_ADMIN, module=P.MODULE_MESS, level=P.LEVEL_WARNING,
                  title="Mess payment pending approval", message=text, url=_url('admin_payment_requests'))
    notify_portal(role=roles.WARDEN, hostel_id=student.Hostel_ID_id, module=P.MODULE_MESS, level=P.LEVEL_INFO,
                  title="New mess payment request", message=text, url=_url('admin_payment_requests'))


def mess_payment_decision(payment_request, approved, actor=None):
    P = _m()
    word = 'approved' if approved else 'rejected'
    notify_portal(recipients=_student_user(payment_request.student), module=P.MODULE_MESS,
                  level=P.LEVEL_SUCCESS if approved else P.LEVEL_DANGER,
                  title=f"Mess payment {word}",
                  message=f"Your mess payment of {_money(payment_request.amount)} was {word}.",
                  url=_url('mess_account_book'), actor=actor)


# ---------------------------------------------------------------- warden queue and student updates

def complaint_filed(complaint):
    P = _m()
    student = complaint.Student_ID
    notify_portal(role=roles.WARDEN, hostel_id=student.Hostel_ID_id, module=P.MODULE_COMPLAINTS,
                  level=P.LEVEL_WARNING, title="New complaint filed",
                  message=f"{_student_name(student)} filed a {complaint.Complaint_Type} complaint.",
                  url=_url('view_complaint', complaint.pk))


def complaint_reviewed(complaint, actor=None):
    P = _m()
    notify_portal(recipients=_student_user(complaint.Student_ID), module=P.MODULE_COMPLAINTS,
                  level=P.LEVEL_INFO, title="Complaint reviewed",
                  message=f"Your {complaint.Complaint_Type} complaint was reviewed by {roles.role_label(roles.get_user_role(actor)) if actor else 'the hostel office'}.",
                  actor=actor)


def visitor_request(visitor_request):
    P = _m()
    student = visitor_request.student
    notify_portal(role=roles.WARDEN, hostel_id=student.Hostel_ID_id, module=P.MODULE_VISITORS,
                  level=P.LEVEL_WARNING, title="Visitor request pending",
                  message=f"{_student_name(student)} asked to receive visitor {visitor_request.visitor.name}.",
                  url=_url('admin_manage_visitor_requests'))


def visitor_decision(visitor_request, actor=None):
    P = _m()
    status = (visitor_request.status or '').upper()
    if status not in ('APPROVED', 'REJECTED'):
        return
    approved = status == 'APPROVED'
    notify_portal(recipients=_student_user(visitor_request.student), module=P.MODULE_VISITORS,
                  level=P.LEVEL_SUCCESS if approved else P.LEVEL_DANGER,
                  title=f"Visitor request {status.lower()}",
                  message=f"Your visitor request for {visitor_request.visitor.name} was {status.lower()}.",
                  url=_url('std_request_history'), actor=actor)


def mess_application(student):
    P = _m()
    text = f"{_student_name(student)} applied for mess membership."
    notify_portal(role=roles.WARDEN, hostel_id=student.Hostel_ID_id, module=P.MODULE_MESS, level=P.LEVEL_WARNING,
                  title="New mess membership request", message=text, url=_url('mess_request'))
    notify_portal(role=roles.UNIVERSITY_ADMIN, module=P.MODULE_MESS, level=P.LEVEL_INFO,
                  title="Mess request pending approval", message=text, url=_url('mess_request'))


def mess_decision(membership, approved, actor=None):
    P = _m()
    word = 'approved' if approved else 'rejected'
    notify_portal(recipients=_student_user(membership.student), module=P.MODULE_MESS,
                  level=P.LEVEL_SUCCESS if approved else P.LEVEL_DANGER,
                  title=f"Mess membership {word}", message=f"Your mess membership application was {word}.",
                  url=_url('mess_status'), actor=actor)


def disciplinary_notice(notice, students, actor=None):
    P = _m()
    label = notice.title or notice.get_notice_type_display()
    hostels = set()
    for student in students:
        hostels.add(student.Hostel_ID_id)
        notify_portal(recipients=_student_user(student), module=P.MODULE_DISCIPLINARY, level=P.LEVEL_DANGER,
                      title="New disciplinary notice", message=f"A disciplinary notice was issued to you: {label}.",
                      url=_url('student_showcase_notices'), actor=actor)
    count = len(students)
    for hostel_id in hostels:
        notify_portal(role=roles.WARDEN, hostel_id=hostel_id, module=P.MODULE_DISCIPLINARY, level=P.LEVEL_INFO,
                      title="Disciplinary notice sent",
                      message=f"{_name(actor)} sent the notice '{label}' to {count} student{'s' if count != 1 else ''}.",
                      url=_url('admin_showcase_notices'), actor=actor)


def notice_published(notice, actor=None):
    P = _m()
    notify_portal(role=roles.STUDENT, module=P.MODULE_NOTICES, level=P.LEVEL_INFO,
                  title="New notice", message=f"A new notice was published: {notice.Title}.",
                  url=_url('student_view_notice', notice.pk), actor=actor)

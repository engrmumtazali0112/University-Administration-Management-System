"""
Room allocation and fee-schedule helpers shared by Add Student, Edit Student,
Assign Hostel and Add Hostel, so occupancy and the 8 semester installments stay
in step whichever page changes them.
"""
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from .models import Payment, Room, RoomType

SEMESTER_COUNT = 8

# Seats per room type, and the default price per semester (Rs.) used when a room has no price.
ROOM_TYPE_CAPACITY = {
    'One Seater': 1, 'Two Seater': 2, 'Three Seater': 3, 'Four Seater': 4, 'Five Seater': 5,
    'Six Seater': 6, 'Seven Seater': 7, 'Eight Seater': 8, 'Nine Seater': 9, 'Ten Seater': 10,
}
DEFAULT_ROOM_PRICES = {
    'One Seater': 12000, 'Two Seater': 10000, 'Three Seater': 9000, 'Four Seater': 8000,
    'Five Seater': 7500, 'Six Seater': 7000, 'Seven Seater': 6500, 'Eight Seater': 6000,
    'Nine Seater': 5500, 'Ten Seater': 5000,
}
FALLBACK_PRICE = 5000


class AllocationError(Exception):
    """A friendly, user-facing reason why a student could not be placed in a room."""


def ensure_room_types():
    """Create any missing RoomType rows (One..Ten Seater). Returns {type_name: RoomType}."""
    existing = {rt.type_name: rt for rt in RoomType.objects.all()}
    for name, capacity in ROOM_TYPE_CAPACITY.items():
        if name not in existing:
            existing[name] = RoomType.objects.create(
                type_name=name, capacity=capacity, price=DEFAULT_ROOM_PRICES[name])
    return existing


def room_semester_price(room):
    """Fee per semester for a room: Room.Price, then its RoomType price, then the default table."""
    if room is None:
        return Decimal(FALLBACK_PRICE)
    if room.Price and room.Price > 0:
        return Decimal(room.Price)
    if room.room_type_info_id and room.room_type_info and room.room_type_info.price:
        return Decimal(room.room_type_info.price)
    return Decimal(DEFAULT_ROOM_PRICES.get(room.Room_Type, FALLBACK_PRICE))


def refresh_room_availability(room):
    room.Students_Alloted = max(0, room.Students_Alloted or 0)
    room.is_available = room.Students_Alloted < room.Capacity
    room.save(update_fields=['Students_Alloted', 'is_available'])


def semester_labels(start_year=None):
    start_year = start_year or timezone.now().year
    labels = []
    for i in range(SEMESTER_COUNT // 2):
        labels.extend([f'Fall-{start_year + i}', f'Spring-{start_year + i + 1}'])
    return labels


def create_installments(student, price_per_semester):
    """Create the 8 semester installments for a student who has none yet."""
    if student.payments.exists():
        return 0
    reg = student.Registration_Number or f'STU{student.pk}'
    for number, label in enumerate(semester_labels(), 1):
        Payment.objects.create(
            Student_ID=student, Fee_Type=label, Amount_Due=price_per_semester, Amount_Paid=0,
            Receipt_Number=f'{reg}-{number}', Fee_Status='UNPAID', Payment_Mode=None,
            Installment_Number=number, Due_Date=None,
        )
    return SEMESTER_COUNT


@transaction.atomic
def allocate_student(student, room):
    """Move a student into a room (and its hostel), keeping occupancy and fees in step.

    * frees a seat in the previous room
    * takes a seat in the new room (raises AllocationError if it is full)
    * sets the student's hostel, per-semester price and total fee
    * creates the 8 installments if the student has none, or re-prices the unpaid ones
    Returns True when the room changed.
    """
    room = Room.objects.select_for_update(of=('self',)).select_related('Hostel_ID', 'room_type_info').get(pk=room.pk)
    previous = student.Room_ID
    changed = previous is None or previous.pk != room.pk

    if changed and room.Students_Alloted >= room.Capacity:
        raise AllocationError(f"Room {room.Room_No} is full ({room.Students_Alloted}/{room.Capacity} seats taken).")

    if changed and previous is not None:
        previous = Room.objects.select_for_update().get(pk=previous.pk)
        previous.Students_Alloted = max(0, previous.Students_Alloted - 1)
        refresh_room_availability(previous)
    if changed:
        room.Students_Alloted += 1
        refresh_room_availability(room)

    price = room_semester_price(room)
    student.Room_ID = room
    student.Hostel_ID = room.Hostel_ID
    student.room_price = price
    student.total_fee = price * SEMESTER_COUNT
    student.save(update_fields=['Room_ID', 'Hostel_ID', 'room_price', 'total_fee'])

    if not create_installments(student, price):
        student.payments.exclude(Fee_Status='PAID').update(Amount_Due=price)
    Payment.update_student_fee_status(student)
    return changed


@transaction.atomic
def release_student(student):
    """Free the student's seat (used before deleting a student)."""
    if student.Room_ID_id:
        room = Room.objects.select_for_update().get(pk=student.Room_ID_id)
        room.Students_Alloted = max(0, room.Students_Alloted - 1)
        refresh_room_availability(room)


@transaction.atomic
def unassign_student(student):
    """Take a student out of their room and hostel. Returns the room they left (or None).

    Fee installments are kept: paid ones are history, and unpaid ones are re-priced the
    next time the student is allocated a room.
    """
    if not student.Room_ID_id:
        if student.Hostel_ID_id:
            student.Hostel_ID = None
            student.save(update_fields=['Hostel_ID'])
        return None
    room = Room.objects.select_for_update(of=('self',)).select_related('Hostel_ID').get(pk=student.Room_ID_id)
    room.Students_Alloted = max(0, room.Students_Alloted - 1)
    refresh_room_availability(room)
    student.Room_ID = None
    student.Hostel_ID = None
    student.save(update_fields=['Room_ID', 'Hostel_ID'])
    return room

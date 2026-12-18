"""
Small server-side validation helpers for the function-based views.

Every view that reads request.POST should validate it on the server too, never
only in the browser. These helpers read one field, check it, and collect a
friendly message for each problem so the view can show all of them at once:

    v = FormValidator(request.POST)
    name = v.text('hostel_name', 'Hostel name', max_length=255)
    students = v.integer('no_of_students', 'Student capacity', min_value=300)
    if v.errors:
        v.flash(request)            # one red Django message per problem
        return redirect('add_hostel')
"""
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.validators import validate_email

CNIC_RE = re.compile(r'^\d{5}-\d{7}-\d$')
PHONE_RE = re.compile(r'^\+?[0-9][0-9\s-]{8,16}$')
# Pakistani mobile numbers: 03XXXXXXXXX, 03XX-XXXXXXX, +923XXXXXXXXX or 00923XXXXXXXXX.
PK_MOBILE_RE = re.compile(r'^(?:\+92|0092|0)3\d{2}-?\d{7}$')
# Letters (any language), spaces, dots, apostrophes and hyphens: "Muhammad Ali", "O'Neil", "Abdul-Rehman".
PERSON_NAME_RE = re.compile(r"^[^\W\d_](?:[^\W\d_]|[ .'-])*$")
# Common misspellings of popular mail domains. Syntax-valid addresses on these domains are
# still accepted; the profile page only shows a "did you mean ...?" hint.
EMAIL_DOMAIN_TYPOS = {
    'gnmail.com': 'gmail.com', 'gmial.com': 'gmail.com', 'gmai.com': 'gmail.com', 'gamil.com': 'gmail.com',
    'gmaill.com': 'gmail.com', 'gmail.co': 'gmail.com', 'gmail.con': 'gmail.com', 'gmal.com': 'gmail.com',
    'hotmial.com': 'hotmail.com', 'hotmai.com': 'hotmail.com', 'hotmail.co': 'hotmail.com',
    'yaho.com': 'yahoo.com', 'yahooo.com': 'yahoo.com', 'yahoo.co': 'yahoo.com',
    'outlok.com': 'outlook.com', 'outllok.com': 'outlook.com', 'outlook.co': 'outlook.com',
}


def is_valid_email(value):
    """Strict email syntax check (Django's validator plus a few extra rules).

    Only the *format* is checked: a well-formed address on a domain that looks like a
    typo (user@gnmail.com) is accepted, a malformed one (user@gmail, user@@x.com,
    user@x..com, user name@x.com) is rejected.
    """
    value = (value or '').strip()
    if not value or len(value) > 254 or value.count('@') != 1:
        return False
    try:
        validate_email(value)
    except ValidationError:
        return False
    local, domain = value.rsplit('@', 1)
    if local.startswith('.') or local.endswith('.') or '..' in local:
        return False
    labels = domain.split('.')
    if len(labels) < 2 or not re.fullmatch(r'[A-Za-z]{2,24}', labels[-1]):
        return False
    return all(label and not label.startswith('-') and not label.endswith('-') for label in labels)


def email_domain_suggestion(value):
    """'gmail.com' for 'x@gnmail.com', otherwise ''."""
    domain = (value or '').rsplit('@', 1)[-1].lower()
    return EMAIL_DOMAIN_TYPOS.get(domain, '')


def normalize_pk_mobile(value):
    """Strip spaces; returns the cleaned number, or '' when it is not a Pakistani mobile."""
    cleaned = re.sub(r'\s+', '', value or '')
    return cleaned if PK_MOBILE_RE.match(cleaned) else ''


class FormValidator:
    def __init__(self, data):
        self.data = data
        self.errors = []

    # ------------------------------------------------------------ helpers
    def _raw(self, name):
        value = self.data.get(name)
        if value is None:
            return ''
        return str(value).strip()

    def error(self, message):
        self.errors.append(message)

    def flash(self, request):
        for message in self.errors:
            messages.error(request, message)

    @property
    def ok(self):
        return not self.errors

    # ------------------------------------------------------------ field types
    def text(self, name, label, required=True, max_length=None, min_length=None, default=''):
        value = self._raw(name)
        if not value:
            if required:
                self.error(f"{label} is required.")
            return default
        if min_length and len(value) < min_length:
            self.error(f"{label} must be at least {min_length} characters.")
        if max_length and len(value) > max_length:
            self.error(f"{label} must be {max_length} characters or fewer.")
        return value

    def integer(self, name, label, required=True, min_value=None, max_value=None, default=None):
        raw = self._raw(name)
        if raw == '':
            if required:
                self.error(f"{label} is required.")
            return default
        try:
            value = int(raw)
        except (TypeError, ValueError):
            self.error(f"{label} must be a whole number.")
            return default
        if min_value is not None and value < min_value:
            self.error(f"{label} must be at least {min_value}.")
        if max_value is not None and value > max_value:
            self.error(f"{label} must be {max_value} or less.")
        return value

    def decimal(self, name, label, required=True, min_value=None, max_value=None, default=None):
        raw = self._raw(name)
        if raw == '':
            if required:
                self.error(f"{label} is required.")
            return default
        try:
            value = Decimal(raw)
        except (InvalidOperation, TypeError, ValueError):
            self.error(f"{label} must be a number.")
            return default
        if not value.is_finite():
            self.error(f"{label} must be a number.")
            return default
        if min_value is not None and value < Decimal(str(min_value)):
            self.error(f"{label} must be at least {min_value}.")
        if max_value is not None and value > Decimal(str(max_value)):
            self.error(f"{label} must be {max_value} or less.")
        return value

    def email(self, name, label='Email', required=True):
        value = self._raw(name)
        if not value:
            if required:
                self.error(f"{label} is required.")
            return ''
        if not is_valid_email(value):
            self.error(f"Enter a valid {label.lower()} address, for example name@example.com.")
        return value

    def phone(self, name, label='Contact number', required=True):
        value = self._raw(name)
        if not value:
            if required:
                self.error(f"{label} is required.")
            return ''
        if not PHONE_RE.match(value):
            self.error(f"{label} must be a valid phone number, for example 0300-1234567.")
        return value

    def cnic(self, name, label='CNIC', required=True):
        value = self._raw(name)
        if not value:
            if required:
                self.error(f"{label} is required.")
            return ''
        if not CNIC_RE.match(value):
            self.error(f"{label} must be in the format 12345-1234567-1.")
        return value

    def date(self, name, label, required=True, not_before=None, not_after=None, formats=('%Y-%m-%d',)):
        raw = self._raw(name)
        if not raw:
            if required:
                self.error(f"{label} is required.")
            return None
        value = None
        for fmt in formats:
            try:
                value = datetime.strptime(raw, fmt).date()
                break
            except ValueError:
                continue
        if value is None:
            self.error(f"{label} must be a valid date (YYYY-MM-DD).")
            return None
        if not_before is not None and value < not_before:
            when = 'today' if not_before == date.today() else not_before.isoformat()
            self.error(f"{label} cannot be before {when}.")
        if not_after is not None and value > not_after:
            self.error(f"{label} cannot be after {not_after.isoformat()}.")
        return value

    def choice(self, name, label, choices, required=True, default=None):
        value = self._raw(name)
        if not value:
            if required:
                self.error(f"Please select {label.lower()}.")
            return default
        allowed = [c[0] if isinstance(c, (list, tuple)) else c for c in choices]
        if value not in allowed:
            self.error(f"{label} has an invalid value.")
            return default
        return value

    def password(self, name, label='Password', confirm_name=None, required=True, user=None):
        value = self.data.get(name) or ''
        if not value:
            if required:
                self.error(f"{label} is required.")
            return ''
        problems = password_problems(value)
        if problems:
            self.error(f"{label} must {', '.join(problems)}.")
        if confirm_name is not None and value != (self.data.get(confirm_name) or ''):
            self.error("The two passwords do not match.")
        return value


def password_problems(value):
    """Plain-language list of what a password is missing (empty when it is strong enough)."""
    problems = []
    if len(value) < 8:
        problems.append('be at least 8 characters')
    if not re.search(r'[A-Z]', value):
        problems.append('contain an uppercase letter')
    if not re.search(r'[a-z]', value):
        problems.append('contain a lowercase letter')
    if not re.search(r'\d', value):
        problems.append('contain a number')
    return problems


def parse_int(value, default=None):
    """int() that never raises: returns default for '', None or garbage."""
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default

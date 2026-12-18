from django import forms
from .models import MessMembership, MessAttendance
from django import forms

from django import forms
from .models import ShowcaseNotice, Student

# Add this to your hostel/forms.py file
from django import forms
from .models import ShowcaseNotice

# ==========================
# ShowCashes Notices Form
# ==========================

# forms.py
from django import forms
from .models import ShowcaseNotice, Student
from django_select2.forms import ModelSelect2MultipleWidget
# forms.py

from django import forms
from .models import ShowcaseNotice

# forms.py

from django import forms
from .models import ShowcaseNotice
from django.contrib.auth.models import User

class ShowcaseNoticeForm(forms.ModelForm):
    """Disciplinary notice / fine. Validated on the server: at least one student,
    a description of 10+ characters, a non-negative fine (required for the Fine type)
    and a due date that is not in the past."""

    class Meta:
        model = ShowcaseNotice
        fields = ['title', 'description', 'notice_type', 'fine_amount', 'due_date', 'students']
        widgets = {
            'title': forms.TextInput(attrs={'class': 'form-control', 'maxlength': 200, 'placeholder': 'e.g. Late-night noise in Block B'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 4, 'minlength': 10,
                                                 'placeholder': 'What happened and what the student must do'}),
            'notice_type': forms.Select(attrs={'class': 'form-control'}),
            'fine_amount': forms.NumberInput(attrs={'class': 'form-control', 'min': 0, 'step': '0.01', 'placeholder': '0.00'}),
            'due_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}, format='%Y-%m-%d'),
            'students': forms.SelectMultiple(attrs={'class': 'select2', 'style': 'width: 100%;'}),
        }
        labels = {'fine_amount': 'Fine amount (Rs)', 'due_date': 'Due date', 'notice_type': 'Notice type'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['students'].required = True
        self.fields['students'].error_messages['required'] = 'Select at least one student.'
        self.fields['students'].queryset = Student.objects.order_by('F_Name', 'L_Name')
        self.fields['students'].label_from_instance = (
            lambda st: f"{st.F_Name} {st.L_Name} ({st.Registration_Number or 'no reg. no'})")
        self.fields['notice_type'].error_messages['required'] = 'Choose a notice type.'
        self.fields['description'].error_messages['required'] = 'Description is required.'

    def clean_description(self):
        text = (self.cleaned_data.get('description') or '').strip()
        if len(text) < 10:
            raise forms.ValidationError('Description must be at least 10 characters.')
        return text

    def clean_fine_amount(self):
        amount = self.cleaned_data.get('fine_amount')
        if amount is not None and amount < 0:
            raise forms.ValidationError('Fine cannot be negative.')
        return amount

    def clean_due_date(self):
        from django.utils import timezone
        due = self.cleaned_data.get('due_date')
        changed = self.instance.pk is None or 'due_date' in self.changed_data
        if due and changed and due < timezone.localdate():
            raise forms.ValidationError('Due date cannot be in the past.')
        return due

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('notice_type') == 'fine' and not cleaned.get('fine_amount'):
            self.add_error('fine_amount', 'Enter the fine amount for a Fine notice.')
        return cleaned


# ==========================
# Mess Membership Form
# ==========================

class MessMembershipForm(forms.ModelForm):
    class Meta:
        model = MessMembership
        fields = ['start_date', 'end_date']  # Fields that will be included in the form

    # Customize the widget to use date input for better UI
    start_date = forms.DateField(widget=forms.DateInput(attrs={'type': 'date'}))
    end_date = forms.DateField(widget=forms.DateInput(attrs={'type': 'date'}))

# ==========================
# Mess Attendance Form
# ==========================

class MessAttendanceForm(forms.ModelForm):
    class Meta:
        model = MessAttendance
        fields = ['is_present']  # Only the attendance status is needed for the form



# ==========================
# Student self-service profile
# ==========================

PROFILE_PHOTO_MAX_MB = 3
PROFILE_PHOTO_FORMATS = {'JPEG': 'jpg', 'PNG': 'png', 'WEBP': 'webp'}


class StudentProfileForm(forms.Form):
    """What a student may change on their own profile page.

    Registration number, hostel, room and fees stay read-only here: they are managed
    by the University Admin / Warden. Email is checked for strict syntax and uniqueness;
    the contact number must be a Pakistani mobile number; the photo must be a real
    JPG / PNG / WEBP image of at most PROFILE_PHOTO_MAX_MB MB.
    """
    first_name = forms.CharField(label='First name', max_length=50)
    last_name = forms.CharField(label='Last name', max_length=50)
    father_name = forms.CharField(label="Father's name", max_length=50)
    email = forms.CharField(label='Email address', max_length=254)
    contact_info = forms.CharField(label='Contact number', max_length=20)
    department = forms.CharField(label='Department', max_length=100)
    address = forms.CharField(label='Address', max_length=500, min_length=5, widget=forms.Textarea)
    profile_picture = forms.ImageField(label='Profile photo', required=False)
    remove_picture = forms.BooleanField(required=False)

    def __init__(self, *args, student=None, **kwargs):
        self.student = student
        super().__init__(*args, **kwargs)
        self.fields['address'].error_messages['min_length'] = 'Address must be at least 5 characters.'
        self.fields['profile_picture'].error_messages['invalid_image'] = (
            'This file is not a valid image. Upload a JPG, PNG or WEBP photo.')

    def _person_name(self, field, label):
        from .validation import PERSON_NAME_RE
        value = ' '.join((self.cleaned_data.get(field) or '').split())
        if len(value) < 2:
            raise forms.ValidationError(f'{label} must be at least 2 characters.')
        if not PERSON_NAME_RE.match(value):
            raise forms.ValidationError(f'{label} can only contain letters, spaces, dots, hyphens and apostrophes.')
        return value

    def clean_first_name(self):
        return self._person_name('first_name', 'First name')

    def clean_last_name(self):
        return self._person_name('last_name', 'Last name')

    def clean_father_name(self):
        return self._person_name('father_name', "Father's name")

    def clean_department(self):
        value = ' '.join((self.cleaned_data.get('department') or '').split())
        if len(value) < 2:
            raise forms.ValidationError('Department must be at least 2 characters.')
        return value

    def clean_address(self):
        return (self.cleaned_data.get('address') or '').strip()

    def clean_email(self):
        from .validation import is_valid_email
        value = (self.cleaned_data.get('email') or '').strip().lower()
        if not is_valid_email(value):
            raise forms.ValidationError('Enter a valid email address, for example name@example.com.')
        user = getattr(self.student, 'user', None)
        others = User.objects.filter(email__iexact=value)
        if user is not None:
            others = others.exclude(pk=user.pk)
        if others.exists():
            raise forms.ValidationError('Another account already uses this email address.')
        return value

    def clean_contact_info(self):
        from .validation import normalize_pk_mobile
        value = normalize_pk_mobile(self.cleaned_data.get('contact_info'))
        if not value:
            raise forms.ValidationError(
                'Enter a valid Pakistani mobile number, e.g. 0300-1234567 or +923001234567.')
        return value

    def clean_profile_picture(self):
        import os
        photo = self.cleaned_data.get('profile_picture')
        if not photo or not hasattr(photo, 'content_type'):
            return photo  # nothing new uploaded
        if photo.size > PROFILE_PHOTO_MAX_MB * 1024 * 1024:
            raise forms.ValidationError(f'The photo is too large. The maximum size is {PROFILE_PHOTO_MAX_MB} MB.')
        image = getattr(photo, 'image', None)
        fmt = (getattr(image, 'format', '') or '').upper()
        ext = os.path.splitext(photo.name)[1].lower().lstrip('.')
        if fmt not in PROFILE_PHOTO_FORMATS or ext not in ('jpg', 'jpeg', 'png', 'webp'):
            raise forms.ValidationError('Only JPG, PNG or WEBP photos are allowed.')
        # Clean, predictable file name: student_<id>_<random>.<ext>
        from django.utils.crypto import get_random_string
        sid = getattr(self.student, 'pk', None) or 'new'
        photo.name = f'student_{sid}_{get_random_string(8).lower()}.{PROFILE_PHOTO_FORMATS[fmt]}'
        return photo


# ==========================
# Staff self-service profile (Warden, University Admin, Platform Owner)
# ==========================

def _clean_profile_photo(photo, prefix):
    """Shared photo check: real JPG / PNG / WEBP image, at most PROFILE_PHOTO_MAX_MB MB.
    Renames the upload to <prefix>_<random>.<ext> so stored file names are predictable."""
    import os
    from django.utils.crypto import get_random_string
    if not photo or not hasattr(photo, 'content_type'):
        return photo  # nothing new uploaded
    if photo.size > PROFILE_PHOTO_MAX_MB * 1024 * 1024:
        raise forms.ValidationError(f'The photo is too large. The maximum size is {PROFILE_PHOTO_MAX_MB} MB.')
    image = getattr(photo, 'image', None)
    fmt = (getattr(image, 'format', '') or '').upper()
    ext = os.path.splitext(photo.name)[1].lower().lstrip('.')
    if fmt not in PROFILE_PHOTO_FORMATS or ext not in ('jpg', 'jpeg', 'png', 'webp'):
        raise forms.ValidationError('Only JPG, PNG or WEBP photos are allowed.')
    photo.name = f'{prefix}_{get_random_string(8).lower()}.{PROFILE_PHOTO_FORMATS[fmt]}'
    return photo


class StaffProfileForm(forms.Form):
    """What a Warden, University Admin or Platform Owner may change on their own profile.
    Role, assigned hostels and permissions stay read-only (managed by higher roles)."""
    first_name = forms.CharField(label='First name', max_length=50)
    last_name = forms.CharField(label='Last name', max_length=50)
    email = forms.CharField(label='Email address', max_length=254)
    contact_info = forms.CharField(label='Phone number', max_length=20, required=False)
    department = forms.CharField(label='Department / office', max_length=100, required=False)
    address = forms.CharField(label='Address', max_length=500, required=False, widget=forms.Textarea)
    bio = forms.CharField(label='Short bio', max_length=500, required=False, widget=forms.Textarea)
    photo = forms.ImageField(label='Profile photo', required=False)
    remove_photo = forms.BooleanField(required=False)

    def __init__(self, *args, user=None, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)
        self.fields['photo'].error_messages['invalid_image'] = (
            'This file is not a valid image. Upload a JPG, PNG or WEBP photo.')

    def _person_name(self, field, label):
        from .validation import PERSON_NAME_RE
        value = ' '.join((self.cleaned_data.get(field) or '').split())
        if len(value) < 2:
            raise forms.ValidationError(f'{label} must be at least 2 characters.')
        if not PERSON_NAME_RE.match(value):
            raise forms.ValidationError(f'{label} can only contain letters, spaces, dots, hyphens and apostrophes.')
        return value

    def clean_first_name(self):
        return self._person_name('first_name', 'First name')

    def clean_last_name(self):
        return self._person_name('last_name', 'Last name')

    def clean_email(self):
        from .validation import is_valid_email
        value = (self.cleaned_data.get('email') or '').strip().lower()
        if not is_valid_email(value):
            raise forms.ValidationError('Enter a valid email address, for example name@example.com.')
        others = User.objects.filter(email__iexact=value)
        if self.user is not None:
            others = others.exclude(pk=self.user.pk)
        if others.exists():
            raise forms.ValidationError('Another account already uses this email address.')
        return value

    def clean_contact_info(self):
        from .validation import normalize_pk_mobile
        raw = (self.cleaned_data.get('contact_info') or '').strip()
        if not raw:
            return ''
        value = normalize_pk_mobile(raw)
        if not value:
            raise forms.ValidationError(
                'Enter a valid Pakistani mobile number, e.g. 0300-1234567 or +923001234567.')
        return value

    def clean_department(self):
        return ' '.join((self.cleaned_data.get('department') or '').split())

    def clean_address(self):
        return (self.cleaned_data.get('address') or '').strip()

    def clean_bio(self):
        return (self.cleaned_data.get('bio') or '').strip()

    def clean_photo(self):
        uid = getattr(self.user, 'pk', None) or 'new'
        return _clean_profile_photo(self.cleaned_data.get('photo'), f'user_{uid}')

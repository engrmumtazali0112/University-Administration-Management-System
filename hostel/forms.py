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


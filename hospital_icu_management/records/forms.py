from django import forms
from django.utils import timezone

from .models import MedicalDocument

W = {'class': 'form-control'}
S = {'class': 'form-select'}


class DocumentUploadForm(forms.Form):
    file = forms.FileField(widget=forms.ClearableFileInput(attrs={'class': 'form-control', 'accept': '.pdf,.png,.jpg,.jpeg,.txt'}),
                           help_text='PDF, PNG, JPEG or plain text, up to the configured size limit.')
    document_type = forms.ChoiceField(
        choices=[('', 'Suggest from document text (you confirm later)')] + MedicalDocument.TYPE_CHOICES,
        required=False, widget=forms.Select(attrs=S))
    title = forms.CharField(max_length=200, required=False, widget=forms.TextInput(attrs=W))
    document_date = forms.DateField(required=False, widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}))
    source = forms.ChoiceField(choices=[c for c in MedicalDocument.SOURCE_CHOICES if c[0] != 'demo'],
                               initial='scan', widget=forms.Select(attrs=S))
    source_facility = forms.CharField(max_length=150, required=False, label='Issuing hospital / laboratory',
                                      widget=forms.TextInput(attrs=W))
    confirm_identity = forms.BooleanField(
        required=True, label='I have checked that this document belongs to the patient shown above.')

    def clean_document_date(self):
        d = self.cleaned_data.get('document_date')
        if d and d > timezone.localdate():
            raise forms.ValidationError('The document date cannot be in the future.')
        return d


class DocumentReviewForm(forms.ModelForm):
    checked_against_original = forms.BooleanField(
        required=True, label='I have checked every value below against the original document.')
    append_allergies = forms.BooleanField(
        required=False, label="Append confirmed allergies to the patient's allergy record (adds, never replaces)")
    append_history = forms.BooleanField(
        required=False, label="Append confirmed diagnoses to the patient's medical history (adds, never replaces)")

    class Meta:
        model = MedicalDocument
        fields = ['document_type', 'title', 'document_date', 'source_facility', 'confirmed_summary',
                  'confirmed_diagnoses', 'confirmed_medications', 'confirmed_allergies', 'confirmed_lab_results',
                  'review_note']
        labels = {
            'confirmed_summary': 'Summary', 'confirmed_diagnoses': 'Diagnoses (as written)',
            'confirmed_medications': 'Medications (as written)', 'confirmed_allergies': 'Allergies (as written)',
            'confirmed_lab_results': 'Laboratory results (as written)', 'review_note': 'Reviewer note',
            'source_facility': 'Issuing hospital / laboratory',
        }
        widgets = {
            'document_type': forms.Select(attrs=S), 'title': forms.TextInput(attrs=W),
            'document_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}, format='%Y-%m-%d'),
            'source_facility': forms.TextInput(attrs=W),
            'confirmed_summary': forms.Textarea(attrs={**W, 'rows': 2}),
            'confirmed_diagnoses': forms.Textarea(attrs={**W, 'rows': 2}),
            'confirmed_medications': forms.Textarea(attrs={**W, 'rows': 3}),
            'confirmed_allergies': forms.Textarea(attrs={**W, 'rows': 2}),
            'confirmed_lab_results': forms.Textarea(attrs={**W, 'rows': 3}),
            'review_note': forms.TextInput(attrs=W),
        }

    def clean_document_date(self):
        d = self.cleaned_data.get('document_date')
        if d and d > timezone.localdate():
            raise forms.ValidationError('The document date cannot be in the future.')
        return d


class RejectForm(forms.Form):
    note = forms.CharField(max_length=255, required=True, label='Reason (e.g. wrong patient, unreadable)',
                           widget=forms.TextInput(attrs=W))

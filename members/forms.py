from django import forms

MAX_BYTES = 1024 * 1024


class MemberUploadForm(forms.Form):
    file = forms.FileField(label='CSV file')

    def clean_file(self):
        upload = self.cleaned_data['file']
        if upload.size > MAX_BYTES:
            raise forms.ValidationError('The file is larger than 1 MB.')
        try:
            return upload.read().decode('utf-8-sig')
        except UnicodeDecodeError:
            raise forms.ValidationError(
                'The file is not UTF-8. In Excel, save it as "CSV UTF-8".'
            )

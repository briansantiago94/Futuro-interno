from django import forms
from django.test import SimpleTestCase
from .forms import EntryCloseForm


class KmInputTests(SimpleTestCase):
    def test_text_editor_preserves_integer_and_minimum_validation(self):
        field = EntryCloseForm.base_fields['return_km']
        self.assertIsInstance(field.widget, forms.TextInput)
        self.assertEqual(field.widget.attrs['inputmode'], 'numeric')
        self.assertEqual(field.widget.attrs['data-km-caret'], 'end')
        self.assertEqual(field.clean('206745'), 206745)
        for value in ('-1', 'abc', '12.5'):
            with self.assertRaises(forms.ValidationError):
                field.clean(value)

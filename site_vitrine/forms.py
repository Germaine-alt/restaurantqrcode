from django import forms


class ContactForm(forms.Form):
    nom = forms.CharField(max_length=100, label="Nom")
    restaurant = forms.CharField(max_length=150, label="Nom du restaurant", required=False)
    email = forms.EmailField(label="E-mail")
    message = forms.CharField(widget=forms.Textarea, label="Message")

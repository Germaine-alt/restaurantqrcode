"""
Formulaires d'inscription et de connexion pour l'Administrateur (restaurant).
"""
from django.utils.translation import gettext_lazy as _
from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.db import transaction
from django.utils.text import slugify

from backend.models import Profil, Restaurant, RestaurantUtilisateur, Role

User = get_user_model()


class InscriptionAdminForm(UserCreationForm):
    """
    Inscription d'un nouvel administrateur de restaurant. Crée en une seule
    transaction : le User (mot de passe hashé via Django, jamais en clair),
    son Profil (role=ADMIN), le Restaurant associé - non activé par défaut
    et l'association
    RestaurantUtilisateur qui le désigne comme admin principal.
    """
    email = forms.EmailField(required=True, label=_("Adresse e-mail"))
    nom_restaurant = forms.CharField(max_length=150, required=True, label=_("Nom du restaurant"))

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ["username", "email"]

    def clean_email(self):
        email = self.cleaned_data["email"]
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError(_("Un compte existe déjà avec cette adresse e-mail."))
        return email

    def clean_nom_restaurant(self):
        nom = self.cleaned_data["nom_restaurant"]
        if Restaurant.objects.filter(slug=slugify(nom)).exists():
            raise forms.ValidationError(_("Un restaurant avec un nom très proche existe déjà."))
        return nom

    @transaction.atomic
    def save(self, commit=True):
        user = super().save(commit=False)
        user.email = self.cleaned_data["email"]
        user.save()

        Profil.objects.create(user=user, role=Role.ADMIN)

        restaurant = Restaurant.objects.create(
            nom=self.cleaned_data["nom_restaurant"],
            slug=slugify(self.cleaned_data["nom_restaurant"]),
            actif=False,  # activation manuelle par le Super Administrateur
        )
        RestaurantUtilisateur.objects.create(
            restaurant=restaurant, utilisateur=user, est_principal=True
        )
        return user


class ConnexionAdminForm(AuthenticationForm):
    """
    Authentification standard Django (session, cf. section 4). Séparée de
    AuthenticationForm pour permettre une personnalisation future (libellés,
    messages d'erreur) sans toucher aux vues.
    """
    username = forms.CharField(
        label=_("Nom d'utilisateur"), widget=forms.TextInput(attrs={"autofocus": True})
    )
    password = forms.CharField(
        label=_("Mot de passe"),
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )
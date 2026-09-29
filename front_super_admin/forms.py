"""
Formulaires du Super Administrateur : connexion, et création manuelle d'un
compte admin + restaurant (distincte de l'auto-inscription de front_admin -
section 3.3 : "Création d'un compte admin (restaurant)" par le super admin).
"""
from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm
from django.db import transaction
from django.utils.text import slugify

from backend.models import Profil, Restaurant, RestaurantUtilisateur, Role

from .utils import generer_mot_de_passe_temporaire

User = get_user_model()


class ConnexionSuperAdminForm(AuthenticationForm):
    username = forms.CharField(
        label="Nom d'utilisateur", widget=forms.TextInput(attrs={"autofocus": True})
    )

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if not user.is_superuser:
            raise forms.ValidationError(
                "Ce compte n'a pas les droits Super Administrateur.", code="not_superuser"
            )


class SuperAdminCreationForm(forms.ModelForm):
    """
    Création d'un compte admin + restaurant par le Super Administrateur.
    Pas de saisie de mot de passe : un mot de passe temporaire est généré et
    affiché une seule fois par la vue (comme pour la réinitialisation).
    """
    nom_restaurant = forms.CharField(max_length=150, label="Restaurant")
    activer_immediatement = forms.BooleanField(
        required=False, initial=True, label="Activer le compte immédiatement"
    )

    class Meta:
        model = User
        fields = ["username", "email"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.mot_de_passe_temporaire = None
        self.fields["email"].required = True
        textes = {
            "username": ("Nom d'utilisateur", "Ex. : resto_le_jardin"),
            "email": ("E-mail", "exemple@restaurant.com"),
            "nom_restaurant": ("Restaurant", "Nom du restaurant"),
        }
        for nom, (label, placeholder) in textes.items():
            self.fields[nom].label = label
            self.fields[nom].help_text = ""
            self.fields[nom].widget.attrs["placeholder"] = placeholder

    def clean_email(self):
        email = self.cleaned_data["email"]
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("Un compte existe déjà avec cette adresse e-mail.")
        return email

    def clean_nom_restaurant(self):
        nom = self.cleaned_data["nom_restaurant"]
        if Restaurant.objects.filter(slug=slugify(nom)).exists():
            raise forms.ValidationError("Un restaurant avec un nom très proche existe déjà.")
        return nom

    @transaction.atomic
    def save(self, commit=True):
        user = super().save(commit=False)
        user.email = self.cleaned_data["email"]
        self.mot_de_passe_temporaire = generer_mot_de_passe_temporaire()
        user.set_password(self.mot_de_passe_temporaire)
        user.save()

        Profil.objects.create(user=user, role=Role.ADMIN)

        restaurant = Restaurant.objects.create(
            nom=self.cleaned_data["nom_restaurant"],
            slug=slugify(self.cleaned_data["nom_restaurant"]),
            actif=self.cleaned_data["activer_immediatement"],
        )
        RestaurantUtilisateur.objects.create(
            restaurant=restaurant, utilisateur=user, est_principal=True
        )
        return user
   
    

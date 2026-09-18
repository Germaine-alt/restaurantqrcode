from django import forms
from django.core.exceptions import ValidationError

from .models import Abonnement, Categorie, Produit, Restaurant, RestaurantPhoto


class RestaurantForm(forms.ModelForm):
    """Création / modification des informations d'un restaurant (nom, logo, adresse...)."""

    class Meta:
        model = Restaurant
        fields = [
            "nom", "logo", "adresse", "telephone", "couleur_principale",
            "type_cuisine", "description", "heure_ouverture", "heure_fermeture",
        ]
        widgets = {
            "couleur_principale": forms.TextInput(attrs={"type": "color"}),
            "description": forms.Textarea(attrs={"rows": 3}),
            "heure_ouverture": forms.TimeInput(attrs={"type": "time"}),
            "heure_fermeture": forms.TimeInput(attrs={"type": "time"}),
        }
        # slug et actif ne sont pas modifiables directement par l'admin restaurant :
        # le slug est généré automatiquement, "actif" est réservé au Super Administrateur


class RestaurantPhotoForm(forms.ModelForm):
    """Ajout d'une photo à la galerie du restaurant (fiche vue par le client)."""

    class Meta:
        model = RestaurantPhoto
        fields = ["image"]


class CategorieForm(forms.ModelForm):
    class Meta:
        model = Categorie
        fields = ["nom", "image", "ordre", "active"]

    def __init__(self, *args, restaurant=None, **kwargs):
        # le restaurant est fixé par la vue (à partir de request.user), jamais saisi
        # dans le formulaire lui-même : évite qu'un admin modifie un autre restaurant.
        # Assigné dès __init__ (pas seulement à la sauvegarde) car Categorie n'a pas
        # de validation croisée, mais Produit si (cf. ProduitForm) - même pattern ici
        # par cohérence.
        self.restaurant = restaurant
        super().__init__(*args, **kwargs)
        if restaurant is not None:
            self.instance.restaurant = restaurant

    def save(self, commit=True):
        instance = super().save(commit=False)
        instance.restaurant = self.restaurant
        if commit:
            instance.save()
        return instance


class ProduitForm(forms.ModelForm):
    class Meta:
        model = Produit
        fields = [
            "categorie", "nom", "description", "prix", "image", "disponible",
            "ordre", "prix_promo", "promo_debut", "promo_fin",
        ]
        widgets = {
            "promo_debut": forms.DateTimeInput(
                attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"
            ),
            "promo_fin": forms.DateTimeInput(
                attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"
            ),
        }

    def __init__(self, *args, restaurant=None, **kwargs):
        self.restaurant = restaurant
        super().__init__(*args, **kwargs)
        if restaurant is not None:
            self.fields["categorie"].queryset = Categorie.objects.filter(restaurant=restaurant)
            self.instance.restaurant = restaurant
        # nécessaire pour que le widget accepte ET réaffiche le format envoyé
        # par le navigateur (datetime-local envoie "2025-01-01T10:00")
        self.fields["promo_debut"].input_formats = ["%Y-%m-%dT%H:%M"]
        self.fields["promo_fin"].input_formats = ["%Y-%m-%dT%H:%M"]

    def clean(self):
        cleaned_data = super().clean()
        prix_promo = cleaned_data.get("prix_promo")
        promo_debut = cleaned_data.get("promo_debut")
        promo_fin = cleaned_data.get("promo_fin")
        if prix_promo and (not promo_debut or not promo_fin):
            raise ValidationError(
                "Un prix promotionnel nécessite une date de début et une date de fin."
            )
        if promo_debut and promo_fin and promo_debut >= promo_fin:
            raise ValidationError(
                "La date de début de promotion doit être antérieure à la date de fin."
            )
        return cleaned_data

    def save(self, commit=True):
        instance = super().save(commit=False)
        instance.restaurant = self.restaurant
        if commit:
            instance.save()
        return instance



class RestaurantTableCountForm(forms.Form):
    """
    "Définir le nombre de tables du restaurant" (section 3.2). Ce formulaire ne
    modifie pas directement RestaurantTable : la vue se charge de créer ou
    retirer les tables nécessaires et de régénérer les QR codes en conséquence.
    """
    nombre_tables = forms.IntegerField(
        min_value=1, max_value=200, label="Nombre de tables"
    )


class AbonnementForm(forms.ModelForm):
    """Réservé au Super Administrateur : type et dates d'un abonnement restaurant."""

    class Meta:
        model = Abonnement
        fields = [
            "type_abonnement", "montant", "mode_paiement",
            "date_debut", "date_expiration", "actif",
        ]

    def clean(self):
        cleaned_data = super().clean()
        date_debut = cleaned_data.get("date_debut")
        date_expiration = cleaned_data.get("date_expiration")
        if date_debut and date_expiration and date_debut >= date_expiration:
            raise ValidationError("La date de début doit être antérieure à la date d'expiration.")
        return cleaned_data
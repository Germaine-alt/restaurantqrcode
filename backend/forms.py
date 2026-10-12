from django import forms
from django.core.exceptions import ValidationError

from .models import Abonnement, Categorie, Produit, ProduitPhoto, Restaurant, RestaurantPhoto, RestaurantUtilisateur
from django.contrib.auth import get_user_model
from backend.models import Restaurant
from django.utils.translation import gettext_lazy as _

class RestaurantForm(forms.ModelForm):
    class Meta:
        model = Restaurant
        fields = [
            "nom", "logo", "adresse", "ville", "telephone", "couleur_principale",
            "type_cuisine", "description", "heure_ouverture", "heure_fermeture","latitude", "longitude",
        ]
        widgets = {
            "logo": forms.FileInput(attrs={"accept": "image/*"}),
            "couleur_principale": forms.TextInput(attrs={"type": "color"}),
            "description": forms.Textarea(attrs={"rows": 3}),
            "heure_ouverture": forms.TimeInput(attrs={"type": "time"}),
            "heure_fermeture": forms.TimeInput(attrs={"type": "time"}),
            "latitude": forms.HiddenInput(attrs={"id": "id_latitude"}),
            "longitude": forms.HiddenInput(attrs={"id": "id_longitude"}),
        }
        # rendues facultatives : un restaurant peut ne pas encore avoir
        # positionné sa localisation sur la carte
        field_classes = {}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["latitude"].required = False
        self.fields["longitude"].required = False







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
            "ordre", "prix_promo", "promo_debut", "promo_fin","ingredients",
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
                _("Un prix promotionnel nécessite une date de début et une date de fin.")
            )
        if promo_debut and promo_fin and promo_debut >= promo_fin:
            raise ValidationError(
                _("La date de début de promotion doit être antérieure à la date de fin.")
            )
        return cleaned_data

    def save(self, commit=True):
        instance = super().save(commit=False)
        instance.restaurant = self.restaurant
        if commit:
            instance.save()
        return instance




class ProduitPhotoForm(forms.ModelForm):
    class Meta:
        model = ProduitPhoto
        fields = ["image"]

class RestaurantTableCountForm(forms.Form):
    """
    "Définir le nombre de tables du restaurant" (section 3.2). Ce formulaire ne
    modifie pas directement RestaurantTable : la vue se charge de créer ou
    retirer les tables nécessaires et de régénérer les QR codes en conséquence.
    """
    nombre_tables = forms.IntegerField(
        min_value=1, max_value=200, label=_("Nombre de tables")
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
            raise ValidationError(_("La date de début doit être antérieure à la date d'expiration."))
        return cleaned_data







class ProfilForm(forms.Form):
    username = forms.CharField(max_length=150)
    email = forms.EmailField()
    nom_restaurant = forms.CharField(max_length=150)
    telephone = forms.CharField(max_length=30, required=False)
    adresse = forms.CharField(max_length=255, required=False)

    def __init__(self, *args, user, restaurant, **kwargs):
        self.user = user
        self.restaurant = restaurant
        if not args and "data" not in kwargs:
            kwargs.setdefault("initial", {
                "username": user.username,
                "email": user.email,
                "nom_restaurant": restaurant.nom,
                "telephone": restaurant.telephone,
                "adresse": restaurant.adresse,
            })
        super().__init__(*args, **kwargs)

    def clean_username(self):
        username = self.cleaned_data["username"]
        User = get_user_model()
        if User.objects.filter(username__iexact=username).exclude(pk=self.user.pk).exists():
            raise forms.ValidationError(_("Ce nom d'utilisateur est déjà pris."))
        return username

    def save(self):
        d = self.cleaned_data
        self.user.username, self.user.email = d["username"], d["email"]
        self.user.save(update_fields=["username", "email"])
        self.restaurant.nom = d["nom_restaurant"]
        self.restaurant.telephone = d["telephone"]
        self.restaurant.adresse = d["adresse"]
        self.restaurant.save(update_fields=["nom", "telephone", "adresse"])


class LogoForm(forms.ModelForm):
    class Meta:
        model = Restaurant
        fields = ["logo"]



class PhotoProfilForm(forms.ModelForm):
    class Meta:
        model = RestaurantUtilisateur
        fields = ["photo_profil"]

class FedaPayConfigForm(forms.Form):
    """
    Permet à l'admin du restaurant de renseigner sa PROPRE clé secrète
    FedaPay (créée depuis son propre compte FedaPay), pour que le paiement
    en ligne des commandes de ses clients arrive directement chez lui.
    Champ jamais pré-rempli avec la valeur existante : on ne réaffiche pas
    un secret déjà stocké, on ne fait que le remplacer.
    """
    fedapay_cle_secrete = forms.CharField(
        label=_("Clé secrète FedaPay (sk_live_... ou sk_sandbox_...)"),
        widget=forms.PasswordInput(render_value=False),
    )
    fedapay_secret_webhook = forms.CharField(
        label=_("Secret du endpoint webhook FedaPay (wh_...)"),
        widget=forms.PasswordInput(render_value=False),
        required=False,
        help_text=_(
            "À créer dans le dashboard FedaPay de l'établissement : Webhooks > "
            "New webhook, avec comme URL celle fournie par la plateforme."
        ),
    )

    def __init__(self, *args, restaurant, **kwargs):
        self.restaurant = restaurant
        super().__init__(*args, **kwargs)

    def save(self):
        self.restaurant.set_fedapay_cle_secrete(self.cleaned_data["fedapay_cle_secrete"])
        if self.cleaned_data.get("fedapay_secret_webhook"):
            self.restaurant.set_fedapay_secret_webhook(self.cleaned_data["fedapay_secret_webhook"])
        from django.utils import timezone
        self.restaurant.fedapay_configure_le = timezone.now()
        self.restaurant.save(update_fields=[
            "fedapay_cle_secrete_chiffree", "fedapay_secret_webhook_chiffre", "fedapay_configure_le",
        ])
        return self.restaurant
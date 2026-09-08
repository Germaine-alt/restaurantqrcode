from django.db import models

# Create your models here.
"""
Modèle de données - Application Web de Menu Digital par QR Code

Corrections apportées par rapport au cahier des charges initial :
- FK directe Produit -> Restaurant (isolation stricte des données, sans jointure via Categorie)
- Champs de promotion sur Produit (prix_promo, promo_debut, promo_fin) : la fonctionnalité
  "Ajout de promotions" était citée mais absente du modèle
- Suppression du champ Commande.est_payee (redondant avec le statut du Paiement) :
  une seule source de vérité, exposée via la propriété Commande.est_payee
- Paiement généralisé : peut être rattaché à une Commande OU à un Abonnement
  (le modèle initial ne prévoyait le paiement que côté commande, alors que les
  abonnements sont eux aussi payés en mobile money)
- Abonnement : ajout de montant et mode_paiement (nécessaires aux statistiques
  de revenus prévues côté Super Administrateur)
- RestaurantTable : token UUID imprévisible pour l'URL publique (au lieu de
  l'ID auto-incrémenté), + champ statut préparé pour l'évolution "table occupée/libre"
- RestaurantUtilisateur : association many-to-many restaurant <-> utilisateur
  avec rôle, pour ne pas bloquer l'évolution future "plusieurs comptes par restaurant"
- Categorie : ajout de ordre et active
"""

import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone


# ---------------------------------------------------------------------------
# Rôles et utilisateurs
# ---------------------------------------------------------------------------

class Role(models.TextChoices):
    SUPER_ADMIN = "SUPER_ADMIN", "Super administrateur"
    ADMIN = "ADMIN", "Administrateur restaurant"


class Profil(models.Model):
    """Étend django.contrib.auth.User avec un rôle applicatif."""
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profil"
    )
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.ADMIN)

    def __str__(self):
        return f"{self.user.username} ({self.role})"


# ---------------------------------------------------------------------------
# Restaurant
# ---------------------------------------------------------------------------

class Restaurant(models.Model):
    nom = models.CharField(max_length=150)
    slug = models.SlugField(max_length=160, unique=True)
    logo = models.ImageField(upload_to="restaurants/logos/", blank=True, null=True)
    adresse = models.CharField(max_length=255, blank=True)
    telephone = models.CharField(max_length=30, blank=True)
    actif = models.BooleanField(default=False)  # activé par le super admin
    date_creation = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.nom


class RestaurantUtilisateur(models.Model):
    """
    Association restaurant <-> utilisateur avec rôle. Remplace une simple FK
    admin_user sur Restaurant, pour permettre plusieurs comptes par restaurant
    (serveurs, cuisine...) sans casser le modèle si un seul admin est utilisé
    pour l'instant.
    """
    restaurant = models.ForeignKey(
        Restaurant, on_delete=models.CASCADE, related_name="utilisateurs"
    )
    utilisateur = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="restaurants"
    )
    est_principal = models.BooleanField(default=True)  # admin principal du restaurant

    class Meta:
        unique_together = ("restaurant", "utilisateur")

    def __str__(self):
        return f"{self.utilisateur} @ {self.restaurant}"


class RestaurantTable(models.Model):
    class Statut(models.TextChoices):
        LIBRE = "LIBRE", "Libre"
        OCCUPEE = "OCCUPEE", "Occupée"

    restaurant = models.ForeignKey(
        Restaurant, on_delete=models.CASCADE, related_name="tables"
    )
    numero = models.PositiveIntegerField()
    # token imprévisible pour l'URL publique du QR code (au lieu de l'ID auto-incrémenté)
    token = models.UUIDField(default=uuid.uuid4, editable=False, unique=True)
    qr_code = models.ImageField(upload_to="qrcodes/", blank=True, null=True)
    # préparé pour l'évolution future "table occupée / libre", non exploité pour l'instant
    statut = models.CharField(max_length=10, choices=Statut.choices, default=Statut.LIBRE)

    class Meta:
        unique_together = ("restaurant", "numero")
        ordering = ["numero"]

    def __str__(self):
        return f"Table {self.numero} - {self.restaurant}"

    def get_url_publique(self):
        return f"/menu/{self.token}/"


# ---------------------------------------------------------------------------
# Menu
# ---------------------------------------------------------------------------

class Categorie(models.Model):
    restaurant = models.ForeignKey(
        Restaurant, on_delete=models.CASCADE, related_name="categories"
    )
    nom = models.CharField(max_length=100)
    image = models.ImageField(upload_to="categories/", blank=True, null=True)
    ordre = models.PositiveIntegerField(default=0)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["ordre", "nom"]

    def __str__(self):
        return f"{self.nom} ({self.restaurant})"


class Produit(models.Model):
    # FK directe (au lieu de passer uniquement par categorie.restaurant) :
    # simplifie et sécurise l'isolation stricte des données entre restaurants
    restaurant = models.ForeignKey(
        Restaurant, on_delete=models.CASCADE, related_name="produits"
    )
    categorie = models.ForeignKey(
        Categorie, on_delete=models.CASCADE, related_name="produits"
    )
    nom = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    prix = models.DecimalField(
        max_digits=10, decimal_places=0, validators=[MinValueValidator(0)]
    )
    image = models.ImageField(upload_to="produits/", blank=True, null=True)
    disponible = models.BooleanField(default=True)
    ordre = models.PositiveIntegerField(default=0)

    # Promotion (fonctionnalité citée dans le cahier des charges, absente du modèle initial)
    prix_promo = models.DecimalField(
        max_digits=10, decimal_places=0, null=True, blank=True,
        validators=[MinValueValidator(0)],
    )
    promo_debut = models.DateTimeField(null=True, blank=True)
    promo_fin = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["ordre", "nom"]

    def __str__(self):
        return f"{self.nom} - {self.restaurant}"

    def prix_actuel(self):
        """Retourne le prix promo si la promo est active, sinon le prix normal."""
        maintenant = timezone.now()
        if self.prix_promo and self.promo_debut and self.promo_fin:
            if self.promo_debut <= maintenant <= self.promo_fin:
                return self.prix_promo
        return self.prix

    def clean(self):
        if self.categorie_id and self.categorie.restaurant_id != self.restaurant_id:
            raise ValidationError(
                "La catégorie doit appartenir au même restaurant que le produit."
            )


# ---------------------------------------------------------------------------
# Commandes
# ---------------------------------------------------------------------------

class Commande(models.Model):
    class Statut(models.TextChoices):
        EN_ATTENTE = "EN_ATTENTE", "En attente"
        EN_PREPARATION = "EN_PREPARATION", "En préparation"
        SERVIE = "SERVIE", "Servie"

    class ModePaiement(models.TextChoices):
        MOBILE_MONEY = "MOBILE_MONEY", "Paiement mobile"
        TABLE = "TABLE", "Paiement à table"

    restaurant = models.ForeignKey(
        Restaurant, on_delete=models.CASCADE, related_name="commandes"
    )
    table = models.ForeignKey(
        RestaurantTable, on_delete=models.PROTECT, related_name="commandes"
    )
    numero_commande = models.CharField(max_length=30, unique=True)
    statut = models.CharField(
        max_length=20, choices=Statut.choices, default=Statut.EN_ATTENTE
    )
    mode_paiement = models.CharField(max_length=20, choices=ModePaiement.choices)
    # est_payee (bool) retiré : le paiement est tracé exclusivement via le modèle
    # Paiement, pour n'avoir qu'une seule source de vérité (cf. propriété ci-dessous)
    date_commande = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date_commande"]

    def __str__(self):
        return self.numero_commande

    @property
    def est_payee(self):
        return hasattr(self, "paiement") and self.paiement.statut == Paiement.Statut.REUSSI

    def clean(self):
        if self.table_id and self.table.restaurant_id != self.restaurant_id:
            raise ValidationError(
                "La table doit appartenir au même restaurant que la commande."
            )


class LigneCommande(models.Model):
    commande = models.ForeignKey(
        Commande, on_delete=models.CASCADE, related_name="lignes"
    )
    produit = models.ForeignKey(
        Produit, on_delete=models.PROTECT, related_name="lignes_commande"
    )
    quantite = models.PositiveIntegerField(default=1)
    # copié au moment de la commande : le prix facturé ne doit pas changer
    # rétroactivement si le produit est modifié plus tard
    prix_unitaire = models.DecimalField(max_digits=10, decimal_places=0)

    def __str__(self):
        return f"{self.quantite} x {self.produit.nom}"

    @property
    def sous_total(self):
        return self.quantite * self.prix_unitaire


# ---------------------------------------------------------------------------
# Abonnements et paiements
# ---------------------------------------------------------------------------

class Abonnement(models.Model):
    class TypeAbonnement(models.TextChoices):
        MENSUEL = "MENSUEL", "Mensuel"
        ANNUEL = "ANNUEL", "Annuel"

    restaurant = models.OneToOneField(
        Restaurant, on_delete=models.CASCADE, related_name="abonnement"
    )
    type_abonnement = models.CharField(max_length=10, choices=TypeAbonnement.choices)
    montant = models.DecimalField(max_digits=10, decimal_places=0)
    mode_paiement = models.CharField(max_length=20, blank=True)
    date_debut = models.DateTimeField()
    date_expiration = models.DateTimeField()
    actif = models.BooleanField(default=False)

    def __str__(self):
        return f"Abonnement {self.type_abonnement} - {self.restaurant}"

    def est_expire(self):
        return timezone.now() > self.date_expiration


class Paiement(models.Model):
    """
    Modèle de paiement généralisé : rattaché à une Commande (paiement client)
    OU à un Abonnement (paiement restaurant), jamais les deux. Corrige l'oubli
    du cahier des charges initial, qui ne prévoyait le paiement que pour les
    commandes alors que les abonnements sont eux aussi payés en mobile money.
    """
    class Statut(models.TextChoices):
        EN_ATTENTE = "EN_ATTENTE", "En attente"
        REUSSI = "REUSSI", "Réussi"
        ECHOUE = "ECHOUE", "Échoué"

    commande = models.OneToOneField(
        Commande, on_delete=models.CASCADE, related_name="paiement",
        null=True, blank=True,
    )
    abonnement = models.ForeignKey(
        Abonnement, on_delete=models.CASCADE, related_name="paiements",
        null=True, blank=True,
    )
    reference = models.CharField(max_length=100, unique=True)
    # référence renvoyée par l'agrégateur mobile money (Kkiapay ou équivalent)
    reference_externe = models.CharField(max_length=150, blank=True)
    montant = models.DecimalField(max_digits=10, decimal_places=0)
    statut = models.CharField(
        max_length=20, choices=Statut.choices, default=Statut.EN_ATTENTE
    )
    # payload brut du callback de l'agrégateur, utile pour audit/débogage
    details = models.JSONField(blank=True, null=True)
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                check=(
                    models.Q(commande__isnull=False, abonnement__isnull=True)
                    | models.Q(commande__isnull=True, abonnement__isnull=False)
                ),
                name="paiement_commande_xor_abonnement",
            )
        ]

    def __str__(self):
        cible = (
            f"commande {self.commande_id}" if self.commande_id
            else f"abonnement {self.abonnement_id}"
        )
        return f"Paiement {self.reference} ({cible})"
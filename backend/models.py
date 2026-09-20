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
    ville = models.CharField(max_length=100, blank=True)
    telephone = models.CharField(max_length=30, blank=True)
    # page "infos" vue par le client (section 8. Page du restaurant) : type de
    # cuisine affiché sous le nom, description libre, horaires d'ouverture -
    # tous facultatifs pour ne pas bloquer un restaurant qui ne les a pas
    # encore renseignés.
    type_cuisine = models.CharField(
        max_length=150, blank=True,
        help_text="Ex. « Cuisine africaine & européenne » - affiché sous le nom sur la fiche restaurant.",
    )
    description = models.TextField(
        blank=True,
        help_text="Court texte de présentation affiché sur la fiche restaurant vue par le client.",
    )
    heure_ouverture = models.TimeField(null=True, blank=True)
    heure_fermeture = models.TimeField(null=True, blank=True)
    # personnalisation du menu vu par le client (section 3.2 : "Personnalisation
    # de ce que le client verra") - couleur d'accent utilisée sur les boutons,
    # badges et onglets actifs de la page menu
    couleur_principale = models.CharField(max_length=7, default="#FF5A1F")
    actif = models.BooleanField(default=False)  # activé par le super admin
    date_creation = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.nom

    def est_ouvert(self):
        """
        True si l'heure actuelle tombe dans le créneau d'ouverture. Gère le
        cas d'un créneau à cheval sur minuit (ex. 18h -> 2h) ; retourne None
        si les horaires ne sont pas renseignés (le template affiche alors
        seulement le créneau, sans badge Ouvert/Fermé).
        """
        if not self.heure_ouverture or not self.heure_fermeture:
            return None
        maintenant = timezone.localtime().time()
        if self.heure_ouverture <= self.heure_fermeture:
            return self.heure_ouverture <= maintenant <= self.heure_fermeture
        return maintenant >= self.heure_ouverture or maintenant <= self.heure_fermeture


    def statut_compte(self):
        """
        Statut affiché côté super admin (Actif / En attente / Suspendu).
        Le modèle ne stocke qu'un booléen `actif` (activé/désactivé par le
        super admin) ; on distingue ici "jamais encore activé" (en attente,
        cas d'un nouveau restaurant) de "désactivé après avoir été actif"
        (suspendu, typiquement après expiration d'abonnement - section 7).
        """
        if self.actif:
            return "actif"
        abonnement = getattr(self, "abonnement", None)
        if abonnement is None or abonnement.date_debut > timezone.now():
            return "en_attente"
        return "suspendu"    

    def plage_horaire(self):
        """Format compact type « 8h - 23h » (ou « 8h30 » si les minutes ne sont pas nulles)."""
        if not self.heure_ouverture or not self.heure_fermeture:
            return ""

        def formater(heure):
            return f"{heure.hour}h" if heure.minute == 0 else f"{heure.hour}h{heure.minute:02d}"

        return f"{formater(self.heure_ouverture)} - {formater(self.heure_fermeture)}"


class RestaurantPhoto(models.Model):
    """
    Galerie de photos (plats, salle...) affichée sur la fiche restaurant vue
    par le client - section 8 du cahier des charges. Distincte de
    Restaurant.logo, qui reste l'icône/avatar utilisé dans le header et les
    listes.
    """
    restaurant = models.ForeignKey(
        Restaurant, on_delete=models.CASCADE, related_name="galerie"
    )
    image = models.ImageField(upload_to="restaurants/galerie/")
    ordre = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["ordre", "id"]

    def __str__(self):
        return f"Photo {self.pk} - {self.restaurant}"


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

    @property
    def en_promotion(self):
        """True si une promo est définie ET actuellement dans sa fenêtre de dates."""
        maintenant = timezone.now()
        return bool(
            self.prix_promo
            and self.promo_debut
            and self.promo_fin
            and self.promo_debut <= maintenant <= self.promo_fin
        )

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
    # Optionnels : le client ne crée pas de compte (section 2.1), mais peut
    # renseigner ces informations au moment de la commande (utile pour le
    # contact, et nécessaire de toute façon pour initier un paiement mobile
    # money). Absents pour les commandes existantes créées avant cet ajout.
    nom_client = models.CharField(max_length=100, blank=True)
    telephone_client = models.CharField(max_length=30, blank=True)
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

    @property
    def montant_total(self):
        return sum((ligne.sous_total for ligne in self.lignes.all()), start=0)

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



# ---------------------------------------------------------------------------
# Messagerie- Email
# ---------------------------------------------------------------------------

class MessageContact(models.Model):
    nom = models.CharField(max_length=150)
    restaurant = models.CharField(max_length=150, blank=True, null=True)
    email = models.EmailField()
    message = models.TextField()
    date_envoi = models.DateTimeField(auto_now_add=True)
    lu = models.BooleanField(default=False)  # Pratique pour marquer les messages traités

    class Meta:
        ordering = ["-date_envoi"]
        verbose_name = "Message de contact"

    def __str__(self):
        return f"Message de {self.nom} ({self.restaurant or 'Sans restaurant'})"



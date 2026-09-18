import uuid as uuid_module

from rest_framework import serializers

from .models import Categorie, Commande, LigneCommande, Paiement, Produit, Restaurant, RestaurantPhoto


class RestaurantPhotoSerializer(serializers.ModelSerializer):
    class Meta:
        model = RestaurantPhoto
        fields = ["id", "image", "ordre"]


class RestaurantPublicSerializer(serializers.ModelSerializer):
    """Informations affichées au client pour personnaliser le menu (section 3.2 'Personnalisation')."""
    galerie = RestaurantPhotoSerializer(many=True, read_only=True)
    est_ouvert = serializers.SerializerMethodField()

    class Meta:
        model = Restaurant
        fields = [
            "nom", "slug", "logo", "adresse", "telephone",
            "type_cuisine", "description", "heure_ouverture", "heure_fermeture",
            "est_ouvert", "galerie",
        ]

    def get_est_ouvert(self, obj):
        return obj.est_ouvert()


class ProduitPublicSerializer(serializers.ModelSerializer):
    prix_actuel = serializers.SerializerMethodField()

    class Meta:
        model = Produit
        fields = ["id", "nom", "description", "prix", "prix_actuel", "image", "disponible"]

    def get_prix_actuel(self, obj):
        return obj.prix_actuel()


class CategoriePublicSerializer(serializers.ModelSerializer):
    produits = serializers.SerializerMethodField()

    class Meta:
        model = Categorie
        fields = ["id", "nom", "image", "produits"]

    def get_produits(self, obj):
        # seuls les produits disponibles sont exposés côté client
        produits = obj.produits.filter(disponible=True)
        return ProduitPublicSerializer(produits, many=True).data


class MenuPublicSerializer(serializers.Serializer):
    """Réponse combinée pour l'écran de menu ouvert après le scan du QR code."""
    restaurant = RestaurantPublicSerializer()
    numero_table = serializers.IntegerField()
    categories = CategoriePublicSerializer(many=True)


class LigneCommandeCreateSerializer(serializers.Serializer):
    produit_id = serializers.IntegerField()
    quantite = serializers.IntegerField(min_value=1)


class CommandeCreateSerializer(serializers.Serializer):
    """
    Création d'une commande à partir du panier du client.
    """

    mode_paiement = serializers.ChoiceField(
        choices=Commande.ModePaiement.choices
    )

    lignes = LigneCommandeCreateSerializer(many=True)

    def validate_lignes(self, lignes):
        if not lignes:
            raise serializers.ValidationError(
                "Le panier ne peut pas être vide."
            )
        return lignes

    def create(self, validated_data):
        table = self.context["table"]

        produit_ids = [
            ligne["produit_id"]
            for ligne in validated_data["lignes"]
        ]

        produits = {
            produit.id: produit
            for produit in Produit.objects.filter(
                id__in=produit_ids,
                restaurant=table.restaurant,
                disponible=True,
            )
        }

        if len(produits) != len(set(produit_ids)):
            raise serializers.ValidationError(
                "Un ou plusieurs produits sont indisponibles "
                "ou n'appartiennent pas à ce restaurant."
            )

        commande = Commande.objects.create(
            restaurant=table.restaurant,
            table=table,
            numero_commande=uuid_module.uuid4().hex[:12].upper(),
            mode_paiement=validated_data["mode_paiement"],
        )

        lignes_a_creer = [
            LigneCommande(
                commande=commande,
                produit=produits[ligne["produit_id"]],
                quantite=ligne["quantite"],
                prix_unitaire=produits[
                    ligne["produit_id"]
                ].prix_actuel(),
            )
            for ligne in validated_data["lignes"]
        ]

        LigneCommande.objects.bulk_create(lignes_a_creer)

        # Paiement mobile : création du paiement en attente.
        if validated_data["mode_paiement"] == Commande.ModePaiement.MOBILE_MONEY:

            montant = sum(
                ligne.sous_total
                for ligne in commande.lignes.all()
            )

            paiement = Paiement.objects.create(
                commande=commande,
                reference=f"MK-{commande.numero_commande}",
                montant=montant,
                statut=Paiement.Statut.EN_ATTENTE,
            )

        return commande


class LigneCommandeSerializer(serializers.ModelSerializer):
    produit_nom = serializers.CharField(source="produit.nom", read_only=True)

    class Meta:
        model = LigneCommande
        fields = ["id", "produit", "produit_nom", "quantite", "prix_unitaire", "sous_total"]


class CommandeSerializer(serializers.ModelSerializer):
    """Utilisé côté Client (suivi de statut) et côté Admin (tableau de bord temps réel)."""
    lignes = LigneCommandeSerializer(many=True, read_only=True)
    numero_table = serializers.IntegerField(source="table.numero", read_only=True)
    est_payee = serializers.BooleanField(read_only=True)

    class Meta:
        model = Commande
        fields = [
            "id", "numero_commande", "numero_table", "statut", "mode_paiement",
            "est_payee", "date_commande", "lignes",
        ]


class CommandeStatutUpdateSerializer(serializers.ModelSerializer):
    """L'admin ne peut modifier QUE le statut, jamais les lignes ou le restaurant d'une commande."""

    class Meta:
        model = Commande
        fields = ["statut"]


class PaiementWebhookSerializer(serializers.Serializer):
    """
    Payload du callback de l'agrégateur mobile money (Kkiapay ou équivalent).
    Les noms de champs exacts dépendent du prestataire retenu — à adapter à sa
    documentation. La vérification de signature se fait AVANT la
    désérialisation (cf. views.PaiementWebhookAPIView._signature_valide).
    """
    reference = serializers.CharField()
    statut = serializers.ChoiceField(choices=[Paiement.Statut.REUSSI, Paiement.Statut.ECHOUE])
    montant = serializers.DecimalField(max_digits=10, decimal_places=0)
    reference_externe = serializers.CharField(required=False, allow_blank=True)
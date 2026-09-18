import hashlib
import hmac
from django.shortcuts import render
from django.conf import settings
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Commande, Paiement, RestaurantTable, RestaurantUtilisateur
from .serializers import (
    CommandeCreateSerializer,
    CommandeSerializer,
    CommandeStatutUpdateSerializer,
    MenuPublicSerializer,
    PaiementWebhookSerializer,
)


def get_restaurant_admin(user):
    """
    Retourne le restaurant associé à l'utilisateur admin connecté, ou lève une
    erreur 403. Centralise l'isolation stricte des données entre restaurants
    (section 5) : toute vue admin doit passer par ici plutôt que de filtrer "à la main".
    """
    association = (
        RestaurantUtilisateur.objects.filter(utilisateur=user)
        .select_related("restaurant")
        .first()
    )
    if association is None:
        raise PermissionDenied("Aucun restaurant associé à cet utilisateur.")
    return association.restaurant


class MenuPublicAPIView(APIView):
    """GET /menu/<token>/ - menu ouvert après scan du QR code, aucune authentification requise."""
    # authentication_classes = [] (pas seulement permission_classes = [AllowAny]) :
    # sans ça, un cookie de session admin présent dans le même navigateur (ex. staff
    # qui teste le menu client après s'être connecté à /admin-restaurant/) fait
    # authentifier la requête par DRF, qui exige alors un jeton CSRF que cette page
    # anonyme n'envoie jamais -> 403 Forbidden alors que rien n'est cassé côté client
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request, token):
        table = get_object_or_404(RestaurantTable, token=token, restaurant__actif=True)
        categories = table.restaurant.categories.filter(active=True)
        data = {
            "restaurant": table.restaurant,
            "numero_table": table.numero,
            "categories": categories,
        }
        return Response(MenuPublicSerializer(data).data)


class CommandeCreateAPIView(APIView):
    """
    POST /commandes/<token>/

    Crée une commande.
    Pour MOBILE_MONEY, initialise également le paiement PayGate.
    """

    # cf. commentaire détaillé dans MenuPublicAPIView : évite un 403 CSRF si un
    # cookie de session admin traîne dans le même navigateur que le client
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request, token):
        table = get_object_or_404(
            RestaurantTable,
            token=token,
            restaurant__actif=True,
        )

        serializer = CommandeCreateSerializer(
            data=request.data,
            context={"table": table},
        )

        serializer.is_valid(raise_exception=True)

        try:
            commande = serializer.save()
        except Exception:
            raise

        response_data = CommandeSerializer(commande).data

        # ---------------------------------------------------------------
        # Paiement mobile
        # ---------------------------------------------------------------

        if commande.mode_paiement == Commande.ModePaiement.MOBILE_MONEY:

            paiement = commande.paiement

            montant = sum(
                ligne.sous_total
                for ligne in commande.lignes.all()
            )

            try:
                resultat_paygate = initier_paiement(
                    reference=paiement.reference,
                    montant=montant,
                    description=(
                        f"Commande {commande.numero_commande} "
                        f"- {commande.restaurant.nom}"
                    ),
                )

            except PayGateError as exc:
                paiement.statut = Paiement.Statut.ECHOUE
                paiement.details = {
                    "erreur": str(exc),
                }
                paiement.save(
                    update_fields=[
                        "statut",
                        "details",
                    ]
                )

                return Response(
                    {
                        "detail": str(exc),
                        "commande": commande.numero_commande,
                    },
                    status=status.HTTP_502_BAD_GATEWAY,
                )

            response_data["paiement"] = {
                "reference": paiement.reference,
                "montant": str(paiement.montant),
                "statut": paiement.statut,
                "paygate": resultat_paygate,
            }

        return Response(
            response_data,
            status=status.HTTP_201_CREATED,
        )

class CommandeDetailAPIView(APIView):
    """GET /commandes/suivi/<numero_commande>/ - suivi de statut côté client (aucune donnée sensible exposée)."""
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request, numero_commande):
        commande = get_object_or_404(Commande, numero_commande=numero_commande)
        return Response(CommandeSerializer(commande).data)


class CommandesAdminListAPIView(APIView):
    """GET /admin/commandes/ - tableau de bord temps réel, isolé par restaurant de l'admin connecté."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        restaurant = get_restaurant_admin(request.user)
        commandes = Commande.objects.filter(restaurant=restaurant).prefetch_related("lignes")
        return Response(CommandeSerializer(commandes, many=True).data)


class CommandeStatutUpdateAPIView(APIView):
    """PATCH /admin/commandes/<id>/statut/ - changement de statut, réservé au restaurant propriétaire de la commande."""
    permission_classes = [IsAuthenticated]

    def patch(self, request, pk):
        restaurant = get_restaurant_admin(request.user)
        # 403 (via 404) si la commande n'appartient pas au restaurant de l'admin connecté
        commande = get_object_or_404(Commande, pk=pk, restaurant=restaurant)
        serializer = CommandeStatutUpdateSerializer(commande, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class PaiementWebhookAPIView(APIView):
    """
    POST /paiements/webhook/ - callback de l'agrégateur mobile money.
    Vérifie la signature AVANT tout traitement (section 5 : "vérifier la
    signature/l'origine de la requête avant de marquer une commande comme payée").
    """
    permission_classes = [AllowAny]

    def post(self, request):
        if not self._signature_valide(request):
            return Response({"detail": "Signature invalide."}, status=status.HTTP_403_FORBIDDEN)

        serializer = PaiementWebhookSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payload = serializer.validated_data

        paiement = get_object_or_404(Paiement, reference=payload["reference"])
        paiement.statut = payload["statut"]
        paiement.reference_externe = payload.get("reference_externe", paiement.reference_externe)
        paiement.details = request.data
        paiement.save()

        # si le paiement concerne un abonnement, on l'active/renouvelle
        if paiement.abonnement_id and paiement.statut == Paiement.Statut.REUSSI:
            abonnement = paiement.abonnement
            abonnement.actif = True
            if abonnement.date_expiration < timezone.now():
                abonnement.date_debut = timezone.now()
            abonnement.save()

        return Response({"detail": "ok"})

    def _signature_valide(self, request):
        """
        Vérification HMAC générique - à adapter au mécanisme réel de
        l'agrégateur retenu (Kkiapay ou équivalent). La clé secrète ne doit
        JAMAIS être écrite en dur dans le code (section 5) : elle vient d'une
        variable d'environnement (settings.PAIEMENT_WEBHOOK_SECRET).
        """
        secret = getattr(settings, "PAIEMENT_WEBHOOK_SECRET", None)
        signature_recue = request.headers.get("X-Signature", "")
        if not secret or not signature_recue:
            return False
        signature_attendue = hmac.new(
            secret.encode(), request.body, hashlib.sha256
        ).hexdigest()
        return hmac.compare_digest(signature_attendue, signature_recue)
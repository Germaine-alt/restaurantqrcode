from django.conf import settings
from django.core.mail import send_mail
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from django.db import transaction
from .sms import notifier_commande_servie   # adapte « sms » au vrai nom de ton fichier
from . import fedapay_client
from .fedapay_client import FedaPayError
from .models import Commande, Paiement, RestaurantTable, RestaurantUtilisateur
from .serializers import (
    CommandeCreateSerializer,
    CommandeSerializer,
    CommandeStatutUpdateSerializer,
    MenuPublicSerializer,
    PaiementWebhookSerializer,
    RestaurantFedaPayConfigSerializer,
)
from .abonnements import activer_abonnement_depuis_paiement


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

    Crée une commande. Pour MOBILE_MONEY, initialise également la transaction
    FedaPay sur le compte du restaurant (cf. commentaire plus bas).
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

        restaurant = table.restaurant
        if (
            serializer.validated_data.get("mode_paiement") == Commande.ModePaiement.MOBILE_MONEY
            and not restaurant.peut_recevoir_paiements_en_ligne()
        ):
            return Response(
                {"detail": "Ce restaurant n'a pas encore configuré le paiement en ligne."},
                status=status.HTTP_409_CONFLICT,
            )

        commande = serializer.save()
        response_data = CommandeSerializer(commande).data

        # ---------------------------------------------------------------
        # Paiement mobile : l'argent va DIRECTEMENT sur le compte FedaPay du
        # restaurant (sa propre clé secrète), jamais sur celui de la
        # plateforme - cf. Restaurant.get_fedapay_cle_secrete.
        # ---------------------------------------------------------------
        if commande.mode_paiement == Commande.ModePaiement.MOBILE_MONEY:
            paiement = commande.paiement
            try:
                resultat = fedapay_client.creer_transaction(
                    restaurant.get_fedapay_cle_secrete(),
                    description=f"Commande {commande.numero_commande} - {restaurant.nom}",
                    montant=paiement.montant,
                    callback_url=request.build_absolute_uri(
                        reverse("client:confirmation", args=[table.token])
                    ),
                    client_telephone=commande.telephone_client,
                    custom_metadata={"reference": paiement.reference, "numero_commande": commande.numero_commande},
                )
            except FedaPayError as exc:
                paiement.statut = Paiement.Statut.ECHOUE
                paiement.details = {"erreur": str(exc)}
                paiement.save(update_fields=["statut", "details"])
                return Response(
                    {"detail": str(exc), "commande": commande.numero_commande},
                    status=status.HTTP_502_BAD_GATEWAY,
                )

            paiement.reference_externe = str(resultat["transaction_id"])
            paiement.save(update_fields=["reference_externe"])

            response_data["paiement"] = {
                "reference": paiement.reference,
                "montant": str(paiement.montant),
                "statut": paiement.statut,
                "url_paiement": resultat["url_paiement"],
            }

        return Response(response_data, status=status.HTTP_201_CREATED)



def _verifier_paiement_en_attente(commande):
    """Filet de sécurité si le webhook FedaPay est en retard ou perdu."""
    paiement = getattr(commande, "paiement", None)
    if not (paiement and paiement.statut == Paiement.Statut.EN_ATTENTE and paiement.reference_externe):
        return
    try:
        data = fedapay_client.recuperer_transaction(
            commande.restaurant.get_fedapay_cle_secrete(), paiement.reference_externe
        )
    except FedaPayError:
        return
    trx = data.get("v1/transaction") or data.get("transaction") or {}
    statut = trx.get("status")
    if statut in ("approved", "transferred"):
        paiement.statut = Paiement.Statut.REUSSI
    elif statut in ("declined", "canceled"):
        paiement.statut = Paiement.Statut.ECHOUE
    else:
        return
    paiement.save(update_fields=["statut"])


class CommandeDetailAPIView(APIView):
    """GET /commandes/suivi/<numero_commande>/ - suivi de statut côté client."""
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request, numero_commande):
        commande = get_object_or_404(
            Commande.objects.select_related("restaurant", "paiement"),
            numero_commande=numero_commande,
        )
        _verifier_paiement_en_attente(commande)
        return Response(CommandeSerializer(commande).data)

class CommandesAdminListAPIView(APIView):
    """GET /admin/commandes/ - tableau de bord temps réel, isolé p
    ar restaurant de l'admin connecté."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        restaurant = get_restaurant_admin(request.user)
        commandes = Commande.objects.visibles_restaurant().filter(restaurant=restaurant).prefetch_related("lignes")
        return Response(CommandeSerializer(commandes, many=True).data)


class CommandeStatutUpdateAPIView(APIView):
    """PATCH /admin/commandes/<id>/statut/ - changement de statut, réservé au restaurant propriétaire de la commande."""
    permission_classes = [IsAuthenticated]

    def patch(self, request, pk):
        restaurant = get_restaurant_admin(request.user)
        commande = get_object_or_404(Commande, pk=pk, restaurant=restaurant)
        ancien_statut = commande.statut
        serializer = CommandeStatutUpdateSerializer(commande, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        commande = serializer.save()
        if (
            ancien_statut != Commande.Statut.SERVIE
            and commande.statut == Commande.Statut.SERVIE
        ):
            transaction.on_commit(lambda: notifier_commande_servie(commande))
        return Response(serializer.data)


class RestaurantFedaPayConfigAPIView(APIView):
    """
    POST /admin/paiement/configurer/ - le restaurant renseigne sa PROPRE clé
    secrète FedaPay (créée depuis son propre compte, indépendant de celui de
    la plateforme). Tant que ce n'est pas fait, ses clients ne peuvent pas
    payer en ligne (cf. CommandeCreateAPIView).
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        restaurant = get_restaurant_admin(request.user)
        serializer = RestaurantFedaPayConfigSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save(restaurant)
        return Response({"detail": "Configuration FedaPay enregistrée.", "url_webhook": _url_webhook(request)})

    def get(self, request):
        # Ne renvoie JAMAIS la clé/le secret : juste s'ils sont configurés ou non.
        restaurant = get_restaurant_admin(request.user)
        return Response({
            "configure": restaurant.peut_recevoir_paiements_en_ligne(),
            "url_webhook": _url_webhook(request),
        })


def _url_webhook(request):
    return request.build_absolute_uri(reverse("backend:paiement-webhook"))


class AbonnementPaiementInitierAPIView(APIView):
    """
    POST /admin/abonnement/paiement/ - le restaurant paie ou renouvelle son
    abonnement (mensuel/annuel). Cet argent va sur LE COMPTE FEDAPAY DE LA
    PLATEFORME (settings.FEDAPAY_SECRET_KEY), jamais sur celui du restaurant.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        restaurant = get_restaurant_admin(request.user)
        abonnement = getattr(restaurant, "abonnement", None)
        if abonnement is None:
            return Response(
                {"detail": "Aucun abonnement n'a encore été créé pour ce restaurant. Contactez le support."},
                status=status.HTTP_404_NOT_FOUND,
            )

        paiement = Paiement.objects.create(
            abonnement=abonnement,
            reference=f"AB-{abonnement.id}-{int(timezone.now().timestamp())}",
            montant=abonnement.montant,
            statut=Paiement.Statut.EN_ATTENTE,
        )

        try:
            resultat = fedapay_client.creer_transaction(
                settings.FEDAPAY_SECRET_KEY,
                description=f"Abonnement {abonnement.get_type_abonnement_display()} - {restaurant.nom}",
                montant=abonnement.montant,
                callback_url=request.build_absolute_uri("/"),
                client_nom=restaurant.nom,
                client_telephone=restaurant.telephone,
            )
        except FedaPayError as exc:
            paiement.statut = Paiement.Statut.ECHOUE
            paiement.details = {"erreur": str(exc)}
            paiement.save(update_fields=["statut", "details"])
            return Response({"detail": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)

        paiement.reference_externe = str(resultat["transaction_id"])
        paiement.save(update_fields=["reference_externe"])

        return Response({
            "reference": paiement.reference,
            "montant": str(paiement.montant),
            "url_paiement": resultat["url_paiement"],
        }, status=status.HTTP_201_CREATED)


def _email_administrateur(restaurant):
    """E-mail du compte lié au restaurant - Restaurant n'a pas de champ e-mail propre."""
    association = (
        RestaurantUtilisateur.objects.filter(restaurant=restaurant)
        .select_related("utilisateur")
        .first()
    )
    if association and association.utilisateur.email:
        return association.utilisateur.email
    return None


def _envoyer_invitation_configuration_fedapay(request, restaurant):
    """
    Envoyée une seule fois, à la première activation de l'abonnement d'un
    restaurant qui n'a pas encore configuré son propre compte FedaPay (cf.
    NotificationView côté front_admin pour le rappel visible dans le
    tableau de bord tant que ce n'est pas fait).
    """
    email = _email_administrateur(restaurant)
    if not email:
        return
    lien = request.build_absolute_uri(reverse("front_admin:paiement_en_ligne"))
    send_mail(
        subject="Activez le paiement en ligne pour vos clients",
        message=(
            f"Bonjour,\n\n"
            f"Votre abonnement pour {restaurant.nom} est maintenant actif !\n\n"
            "Pour que vos clients puissent payer leurs commandes en Mobile Money "
            "directement sur votre propre compte, il reste une dernière étape :\n\n"
            "1. Créez un compte sur https://fedapay.com si vous n'en avez pas déjà un\n"
            "2. Récupérez votre clé secrète API (Développeurs > Clés API)\n"
            f"3. Renseignez-la ici : {lien}\n\n"
            "Sans cette étape, vos clients ne pourront payer qu'à table.\n\n"
            "L'équipe"
        ),
        from_email=getattr(settings, "EMAIL_HOST_USER", None),
        recipient_list=[email],
        fail_silently=True,
    )



# FedaPay envoie un statut d'entité ("status") différent de notre propre
# Paiement.Statut interne : on ne traduit que les statuts définitifs, les
# autres événements (transaction.created, transaction.transferred, etc.) ou
# les statuts intermédiaires (pending) sont accusés réception (200) sans
# modifier le Paiement.
STATUTS_FEDAPAY_VERS_PAIEMENT = {
    "approved": Paiement.Statut.REUSSI,
    "declined": Paiement.Statut.ECHOUE,
    "canceled": Paiement.Statut.ECHOUE,
}


class PaiementWebhookAPIView(APIView):
    """
    POST /paiements/webhook/ - callback FedaPay, commun aux paiements de
    COMMANDE (compte FedaPay du restaurant) et d'ABONNEMENT (compte FedaPay
    de la plateforme).

    Le payload réel de FedaPay est {"name": "...", "entity": {"id", "status", ...}}
    (cf. PaiementWebhookSerializer) - PAS un format libre "reference/statut/montant".
    On retrouve le Paiement via `reference_externe`, qui est l'id de
    transaction FedaPay qu'on a nous-mêmes enregistré à la création de la
    transaction (cf. CommandeCreateAPIView / AbonnementPaiementInitierAPIView).

    Comme ces deux flux utilisent des comptes FedaPay différents, la
    signature n'est vérifiable qu'APRÈS avoir identifié, via l'id de
    transaction contenu dans le corps de la requête, quel secret de webhook
    s'applique - ce lookup ne fait que router la vérification, il ne
    déclenche jamais d'action tant que la signature n'est pas confirmée.
    """
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        serializer = PaiementWebhookSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        nom_evenement = serializer.validated_data["name"]
        entite = serializer.validated_data["entity"]

        transaction_id = str(entite.get("id") or "")
        if not transaction_id:
            return Response({"detail": "id de transaction manquant."}, status=status.HTTP_400_BAD_REQUEST)

        paiement = get_object_or_404(Paiement, reference_externe=transaction_id)
        secret_attendu = self._secret_webhook_pour(paiement)

        signature_recue = request.headers.get("X-FEDAPAY-SIGNATURE", "")
        signature_ok = fedapay_client.verifier_signature_webhook(secret_attendu, request.body, signature_recue)

        # Filet de sécurité tant que l'algorithme exact de signature FedaPay
        # n'est pas confirmé en sandbox (cf. avertissement dans
        # fedapay_client.verifier_signature_webhook) : si la signature ne
        # correspond pas, on ne fait pas confiance aveuglément au corps de la
        # requête, mais on relit directement le statut de la transaction
        # auprès de FedaPay avant de refuser, pour éviter qu'un paiement
        # réellement effectué reste bloqué "Non payée" à cause d'un souci de
        # signature qui nous serait propre.
        statut_source = entite.get("status")
        if not signature_ok:
            cle_secrete = self._cle_secrete_pour(paiement)
            try:
                transaction_confirmee = fedapay_client.recuperer_transaction(cle_secrete, transaction_id)
            except FedaPayError:
                return Response({"detail": "Signature invalide."}, status=status.HTTP_403_FORBIDDEN)
            transaction_confirmee = (
                transaction_confirmee.get("v1/transaction") or transaction_confirmee.get("transaction") or {}
            )
            if str(transaction_confirmee.get("id")) != transaction_id:
                return Response({"detail": "Signature invalide."}, status=status.HTTP_403_FORBIDDEN)
            statut_source = transaction_confirmee.get("status")

        nouveau_statut = STATUTS_FEDAPAY_VERS_PAIEMENT.get(statut_source)
        if nouveau_statut is None:
            # transaction.created, transaction.transferred, statut "pending"... :
            # rien à changer sur le Paiement pour cet événement.
            return Response({"detail": "ok"})

        if paiement.abonnement_id:
            if nouveau_statut == Paiement.Statut.REUSSI:
                premiere_fois = activer_abonnement_depuis_paiement(paiement, request.data)
                restaurant = paiement.abonnement.restaurant
                if premiere_fois and not restaurant.peut_recevoir_paiements_en_ligne():
                    _envoyer_invitation_configuration_fedapay(request, restaurant)
            else:
                paiement.statut = nouveau_statut
                paiement.details = {**(paiement.details or {}), "fedapay": request.data}
                paiement.save(update_fields=["statut", "details"])
            return Response({"detail": "ok"})    


        paiement.statut = nouveau_statut
        paiement.details = request.data
        paiement.save(update_fields=["statut", "details"])

        # E-mail et téléphone réellement saisis par le client sur la page de
        # paiement FedaPay (et non des valeurs renseignées ailleurs sur le
        # site, qu'on ne collecte pas) : uniquement pertinent pour un
        # paiement de commande, jamais d'abonnement.
        if paiement.commande_id and paiement.statut == Paiement.Statut.REUSSI:
            # E-mail réellement saisi par le client sur la page de paiement FedaPay :
            # PAS dans entity.customer.email (toujours vide, c'est le customer par
            # défaut créé à l'ouverture de la transaction) mais dans
            # entity.metadata.paid_customer.email.
            paid_customer = (entite.get("metadata") or {}).get("paid_customer") or {}
            email_fedapay = paid_customer.get("email")

            # Téléphone réellement utilisé pour payer : entity.payment_method.number
            # (préfixé de l'indicatif pays, ex. "2290164000001"), pas dans
            # entity.customer.phone_number (toujours vide lui aussi).
            payment_method = entite.get("payment_method") or {}
            telephone_fedapay = payment_method.get("number") if payment_method.get("method") == "phone" else None

            commande = paiement.commande
            champs_modifies = []
            if email_fedapay and email_fedapay != commande.email_client:
                commande.email_client = email_fedapay
                champs_modifies.append("email_client")
            if telephone_fedapay and telephone_fedapay != commande.telephone_client:
                commande.telephone_client = telephone_fedapay
                champs_modifies.append("telephone_client")
            if champs_modifies:
                commande.save(update_fields=champs_modifies)
            
        return Response({"detail": "ok"})    


    def _secret_webhook_pour(self, paiement):
        """
        Abonnement -> secret de webhook de la plateforme (settings).
        Commande -> secret de webhook PROPRE au restaurant (chiffré en base).
        """
        if paiement.abonnement_id:
            return getattr(settings, "FEDAPAY_WEBHOOK_SECRET", None)
        return paiement.commande.restaurant.get_fedapay_secret_webhook()

    def _cle_secrete_pour(self, paiement):
        """Clé API (pas le secret webhook) du compte concerné, pour relire la transaction en secours."""
        if paiement.abonnement_id:
            return settings.FEDAPAY_SECRET_KEY
        return paiement.commande.restaurant.get_fedapay_cle_secrete()
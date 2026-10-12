import logging
import unicodedata

import requests
from django.conf import settings

from .models import Commande

logger = logging.getLogger(__name__)

AFRIKSMS_URL = "https://api.afriksms.com/api/web/web_v1/outbounds"


# ---------------------------------------------------------------------------
# Utilitaires
# ---------------------------------------------------------------------------

def normaliser_numero(numero):
    """Chiffres uniquement, indicatif inclus, sans + ni 00 (format attendu par AfrikSMS et Ikoddi)."""
    chiffres = "".join(c for c in (numero or "") if c.isdigit())
    if chiffres.startswith("00"):
        chiffres = chiffres[2:]
    return chiffres or None


def sans_accents(texte):
    """Retire les accents pour rester dans l'alphabet SMS standard (160 caractères par SMS)."""
    texte = texte.replace("’", "'")
    decompose = unicodedata.normalize("NFKD", texte)
    return "".join(c for c in decompose if not unicodedata.combining(c))


# ---------------------------------------------------------------------------
# Fournisseurs
# ---------------------------------------------------------------------------

def _envoyer_afriksms(numero, message):
    try:
        r = requests.get(
            f"{AFRIKSMS_URL}/send",
            params={
                "ClientId": settings.AFRIKSMS_CLIENT_ID,
                "ApiKey": settings.AFRIKSMS_API_KEY,
                "SenderId": settings.AFRIKSMS_SENDER_ID,
                "Message": message,
                "MobileNumbers": numero,
            },
            timeout=10,
        )
        data = r.json()
    except (requests.RequestException, ValueError) as exc:
        # On ne logge que le type de l'erreur : son texte complet contient
        # l'URL de la requête, donc la clé API.
        logger.error("AfrikSMS : requête échouée pour %s (%s)", numero, type(exc).__name__)
        return False

    # AfrikSMS répond HTTP 201 en cas de succès : r.ok accepte tout statut < 400.
    # La vraie condition de succès est le code 100 renvoyé dans le corps.
    if r.ok and data.get("code") == 100:
        return True
    logger.error("AfrikSMS : refus pour %s (HTTP %s) : %s", numero, r.status_code, str(data)[:300])
    return False


def _envoyer_ikoddi(numero, message, campagne):
    url = f"https://api.ikoddi.com/api/v1/groups/{settings.IKODDI_ORGANIZATION_ID}/sms"
    try:
        r = requests.post(
            url,
            json={
                "sentTo": [numero],
                "message": message,
                "from": settings.IKODDI_SENDER_ID,
                "smsBroadCast": campagne,
                "messageType": "sms",
            },
            headers={"x-api-key": settings.IKODDI_API_KEY},
            timeout=10,
        )
        r.raise_for_status()
        return True
    except requests.RequestException as exc:
        corps = getattr(getattr(exc, "response", None), "text", "")
        logger.error("Ikoddi : échec pour %s : %s %s", numero, exc, corps[:300])
        return False


def envoyer_sms(numero, message, campagne="Commande servie"):
    """Point d'entrée unique : choisit le fournisseur selon settings.SMS_PROVIDER."""
    numero = normaliser_numero(numero)
    if not numero:
        return False
    if settings.SMS_PROVIDER == "ikoddi":
        return _envoyer_ikoddi(numero, message, campagne)
    return _envoyer_afriksms(numero, message)


# ---------------------------------------------------------------------------
# Notification client
# ---------------------------------------------------------------------------

def notifier_commande_servie(commande):
    """
    SMS envoyé au client quand sa commande payée en ligne passe à SERVIE.
    Appelée via transaction.on_commit depuis CommandeStatutUpdateAPIView.
    Ne lève jamais d'exception : un SMS raté ne doit pas faire échouer le
    changement de statut.
    """
    try:
        # Pas payée en ligne ou pas de numéro (typiquement paiement à table) :
        # rien à envoyer, et on ne consomme pas le verrou.
        if not (commande.est_payee and normaliser_numero(commande.telephone_client)):
            return False

        # Verrou anti-doublon : un seul appel "gagne" le passage False -> True
        marque = Commande.objects.filter(
            pk=commande.pk, sms_service_envoye=False
        ).update(sms_service_envoye=True)
        if not marque:
            return False

        message = sans_accents(
            f"{commande.restaurant.nom} : votre commande {commande.numero_commande} "
            f"est servie. Bon appetit !"
        )
        ok = envoyer_sms(commande.telephone_client, message, campagne="Commande servie")
        if not ok:
            # Échec d'envoi : on remet le drapeau pour permettre un nouvel essai
            Commande.objects.filter(pk=commande.pk).update(sms_service_envoye=False)
        return ok
    except Exception:
        logger.exception("notifier_commande_servie : erreur pour la commande %s", commande.pk)
        return False
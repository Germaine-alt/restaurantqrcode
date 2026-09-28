"""
Client minimal pour l'API FedaPay (https://docs.fedapay.com).

Deux comptes FedaPay distincts entrent en jeu dans l'application :

1. Le compte de LA PLATEFORME (clé dans settings.FEDAPAY_SECRET_KEY) :
   reçoit le paiement des ABONNEMENTS (mensuel/annuel) payés par les
   restaurants.
2. Le compte de CHAQUE RESTAURANT (clé saisie par le restaurant dans son
   tableau de bord, chiffrée en base - cf. Restaurant.get_fedapay_cle_secrete)
   : reçoit le paiement des COMMANDES payées par les clients finaux. La
   plateforme ne touche jamais à cet argent et ne prend aucune commission
   dessus.

Dans les deux cas, on appelle la même API FedaPay, simplement avec la clé
secrète du compte destinataire. Aucune fonctionnalité "Marketplace /
sous-comptes" de FedaPay n'est nécessaire ici puisqu'il n'y a jamais de
partage d'un même paiement entre deux comptes.
"""

import hashlib
import hmac

import requests
from django.conf import settings


class FedaPayError(Exception):
    """Levée quand FedaPay refuse une opération ou est injoignable."""


def _base_url():
    env = getattr(settings, "FEDAPAY_ENV", "sandbox")
    return "https://api.fedapay.com/v1" if env == "live" else "https://sandbox-api.fedapay.com/v1"


def creer_transaction(cle_secrete, *, description, montant, callback_url,
                       client_nom="", client_prenom="Client", client_telephone="",
                       client_email="", custom_metadata=None):
    """
    Crée une transaction FedaPay sur le compte identifié par `cle_secrete`,
    puis génère le lien de paiement (token) que le client doit ouvrir.
    Retourne {"transaction_id", "url_paiement", "brut"}.
    """
    if not cle_secrete:
        raise FedaPayError("Aucune clé FedaPay configurée pour ce compte.")

    # En sandbox, les numéros de test FedaPay (ex. 64000001) sont béninois.
    # Forcer country="tg" fait refuser le numéro : on ne préremplit donc
    # aucun téléphone, et FedaPay propose son pays par défaut (Bénin).
    if getattr(settings, "FEDAPAY_ENV", "sandbox") != "live":
        client_telephone = ""

    entetes = {"Authorization": f"Bearer {cle_secrete}", "Content-Type": "application/json"}
    payload = {
        "description": description,
        "amount": int(montant),
        "currency": {"iso": "XOF"},
        "callback_url": callback_url,
        "customer": {
            "firstname": client_prenom or "Client",
            "lastname": client_nom or "Nemuklik",
            "email": client_email or None,
            "phone_number": {"number": client_telephone, "country": "tg"} if client_telephone else None,
        },
    }
    # FedaPay refuse les champs customer vides plutôt que null
    payload["customer"] = {k: v for k, v in payload["customer"].items() if v}

    if custom_metadata:
        payload["custom_metadata"] = custom_metadata

    try:
        reponse = requests.post(f"{_base_url()}/transactions", json=payload, headers=entetes, timeout=15)
        donnees = reponse.json()
    except requests.RequestException as exc:
        raise FedaPayError(f"Impossible de contacter FedaPay : {exc}") from exc
    except ValueError as exc:
        raise FedaPayError("Réponse FedaPay illisible (pas du JSON).") from exc

    if reponse.status_code >= 400:
        raise FedaPayError(donnees.get("message") or f"FedaPay a refusé la transaction (HTTP {reponse.status_code}).")

    transaction = donnees.get("v1/transaction") or donnees.get("transaction") or {}
    transaction_id = transaction.get("id")
    if not transaction_id:
        raise FedaPayError("Réponse FedaPay inattendue : id de transaction manquant.")

    try:
        reponse_token = requests.post(
            f"{_base_url()}/transactions/{transaction_id}/token",
            headers=entetes, timeout=15,
        )
        donnees_token = reponse_token.json()
    except requests.RequestException as exc:
        raise FedaPayError(f"Transaction créée mais lien de paiement indisponible : {exc}") from exc

    url_paiement = donnees_token.get("url")
    if not url_paiement:
        raise FedaPayError("FedaPay n'a pas renvoyé de lien de paiement.")

    return {"transaction_id": transaction_id, "url_paiement": url_paiement, "brut": donnees}


def recuperer_transaction(cle_secrete, transaction_id):
    """Relit le statut d'une transaction directement chez FedaPay (utile en secours du webhook)."""
    try:
        reponse = requests.get(
            f"{_base_url()}/transactions/{transaction_id}",
            headers={"Authorization": f"Bearer {cle_secrete}"},
            timeout=15,
        )
    except requests.RequestException as exc:
        raise FedaPayError(f"Impossible de relire la transaction FedaPay : {exc}") from exc

    if reponse.status_code >= 400:
        raise FedaPayError(f"FedaPay a répondu HTTP {reponse.status_code} pour la transaction {transaction_id}.")
    try:
        return reponse.json()
    except ValueError as exc:
        raise FedaPayError("Réponse FedaPay illisible (pas du JSON).") from exc

def verifier_signature_webhook(secret_webhook, corps_brut, signature_recue):
    """
    Vérifie l'en-tête X-FEDAPAY-SIGNATURE.

    ATTENTION - à valider en sandbox avant mise en production : FedaPay ne
    publie pas l'algorithme exact de signature dans sa documentation
    publique (seul l'usage de leurs libs officielles PHP/Node est montré).
    Le calcul ci-dessous suit le schéma HMAC-SHA256(corps_brut, secret)
    qu'utilisent la plupart des agrégateurs de la même famille (dont
    FedaPay s'inspire, à la Stripe). Avant le lancement, déclenche un vrai
    webhook depuis le sandbox FedaPay, logue temporairement l'en-tête reçu
    et compare-le à `attendue` ci-dessous pour confirmer le format ; si
    besoin, utilise plutôt le paquet officiel `pip install fedapay` s'il
    expose une fonction de vérification.
    """
    if not secret_webhook or not signature_recue:
        return False
    attendue = hmac.new(secret_webhook.encode(), corps_brut, hashlib.sha256).hexdigest()
    # certains agrégateurs préfixent la signature ("t=...,v1=...") : on gère
    # le cas simple (signature nue) et le cas préfixé par sécurité
    candidate = signature_recue
    if "v1=" in signature_recue:
        candidate = signature_recue.split("v1=")[-1].split(",")[0]
    return hmac.compare_digest(attendue, candidate)
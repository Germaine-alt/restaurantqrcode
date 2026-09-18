from decimal import Decimal
import requests

from django.conf import settings


class PayGateError(Exception):
    """Erreur lors d'une communication avec PayGate."""
    pass


def initier_paiement(
    *,
    reference,
    montant,
    description,
    client_phone="",
):
    """
    Initialise un paiement PayGate.

    ATTENTION :
    Les noms exacts des paramètres doivent correspondre au guide
    d'intégration disponible dans le compte PayGate.
    """

    if not settings.PAYGATE_API_URL:
        raise PayGateError(
            "PAYGATE_API_URL n'est pas configurée."
        )

    if not settings.PAYGATE_AUTH_TOKEN:
        raise PayGateError(
            "PAYGATE_AUTH_TOKEN n'est pas configuré."
        )

    payload = {
        "reference": reference,
        "amount": str(Decimal(montant)),
        "description": description,
        "phone": client_phone,
        "url": settings.PAYGATE_RETURN_URL,
        "callback_url": settings.PAYGATE_CALLBACK_URL,
    }

    headers = {
        "Authorization": f"Bearer {settings.PAYGATE_AUTH_TOKEN}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }

    try:
        response = requests.post(
            settings.PAYGATE_API_URL,
            json=payload,
            headers=headers,
            timeout=settings.PAYGATE_TIMEOUT,
        )
    except requests.RequestException as exc:
        raise PayGateError(
            "Impossible de contacter PayGate."
        ) from exc

    try:
        data = response.json()
    except ValueError:
        raise PayGateError(
            f"Réponse PayGate invalide : HTTP {response.status_code}"
        )

    if not response.ok:
        raise PayGateError(
            data.get("message")
            or data.get("error")
            or "PayGate a refusé la demande de paiement."
        )

    return data
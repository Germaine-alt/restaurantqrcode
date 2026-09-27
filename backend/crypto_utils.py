"""
Chiffrement symétrique des secrets FedaPay (clé API et secret de webhook)
appartenant à chaque restaurant.

Ces valeurs ne doivent JAMAIS être stockées en clair en base de données :
n'importe qui ayant un accès lecture à la base (dump, backup, requête SQL
mal isolée) pourrait sinon se faire passer pour un restaurant et détourner
ses paiements. On les stocke donc chiffrées avec Fernet (AES128-CBC + HMAC),
et on ne les déchiffre qu'au moment précis de l'appel à l'API FedaPay.

La clé de chiffrement (FEDAPAY_ENCRYPTION_KEY) est un secret d'infrastructure
distinct des clés FedaPay elles-mêmes : elle vit uniquement dans une variable
d'environnement, jamais dans le code ni en base.

Génération d'une clé (à faire une seule fois, en local) :
    python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
"""

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


def _fernet():
    cle = getattr(settings, "FEDAPAY_ENCRYPTION_KEY", None)
    if not cle:
        raise ImproperlyConfigured(
            "FEDAPAY_ENCRYPTION_KEY n'est pas définie. Générez-en une avec "
            "Fernet.generate_key() et placez-la dans une variable d'environnement."
        )
    return Fernet(cle.encode() if isinstance(cle, str) else cle)


def chiffrer(valeur_claire):
    """str -> bytes chiffrés (à stocker dans un BinaryField), ou None."""
    if not valeur_claire:
        return None
    return _fernet().encrypt(valeur_claire.encode())


def dechiffrer(valeur_chiffree):
    """bytes chiffrés -> str en clair, ou None si vide/invalide."""
    if not valeur_chiffree:
        return None
    try:
        return _fernet().decrypt(bytes(valeur_chiffree)).decode()
    except InvalidToken:
        # clé de chiffrement changée, ou donnée corrompue : on ne casse pas
        # l'appelant, on force juste une reconfiguration côté restaurant
        return None
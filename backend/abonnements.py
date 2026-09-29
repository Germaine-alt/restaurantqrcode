from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from .models import Abonnement, Paiement

PRIX_ABONNEMENT = {
    Abonnement.TypeAbonnement.MENSUEL: {"montant": 30000, "duree": timedelta(days=30)},
    Abonnement.TypeAbonnement.ANNUEL: {"montant": 300000, "duree": timedelta(days=365)},
}


def activer_abonnement_depuis_paiement(paiement, donnees_brutes=None):
    """Idempotent : sans effet si le paiement est déjà REUSSI. Retourne True si activé maintenant."""
    with transaction.atomic():
        paiement = Paiement.objects.select_for_update().get(pk=paiement.pk)
        if paiement.statut == Paiement.Statut.REUSSI:
            return False

        abonnement = paiement.abonnement
        type_paye = (paiement.details or {}).get("type_abonnement")
        if type_paye not in PRIX_ABONNEMENT:
            type_paye = (
                abonnement.type_abonnement
                if abonnement.type_abonnement in PRIX_ABONNEMENT
                else Abonnement.TypeAbonnement.MENSUEL
            )
        infos = PRIX_ABONNEMENT[type_paye]
        maintenant = timezone.now()

        # Renouvellement anticipé d'un abonnement PAYANT encore valide : on prolonge.
        # Pendant l'essai (ou si expiré) : la période payée démarre maintenant.
        if abonnement.est_valide() and not abonnement.est_essai():
            debut = abonnement.date_expiration
        else:
            debut = maintenant

        abonnement.type_abonnement = type_paye
        abonnement.montant = infos["montant"]
        abonnement.date_debut = maintenant
        abonnement.date_expiration = debut + infos["duree"]
        abonnement.actif = True
        abonnement.dernier_rappel = ""
        abonnement.save()

        paiement.statut = Paiement.Statut.REUSSI
        if donnees_brutes is not None:
            paiement.details = {**(paiement.details or {}), "fedapay": donnees_brutes}
        paiement.save()
        return True
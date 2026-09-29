from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.core.management.base import BaseCommand
from django.utils import timezone

from backend.models import Abonnement, RestaurantUtilisateur

RANG = {"": 0, "j7": 1, "j3": 2, "j1": 3, "expire": 4}


def palier(reste):
    if reste <= timedelta(0):
        return "expire"
    if reste <= timedelta(days=1):
        return "j1"
    if reste <= timedelta(days=3):
        return "j3"
    if reste <= timedelta(days=7):
        return "j7"
    return ""


class Command(BaseCommand):
    help = "Envoie les rappels de fin d'essai / d'abonnement (à lancer une fois par jour)."

    def handle(self, *args, **options):
        maintenant = timezone.now()
        abonnements = Abonnement.objects.filter(
            actif=True, restaurant__actif=True
        ).select_related("restaurant")

        for abo in abonnements:
            niveau = palier(abo.date_expiration - maintenant)
            if not niveau or RANG[niveau] <= RANG.get(abo.dernier_rappel, 0):
                continue

            asso = (
                RestaurantUtilisateur.objects.filter(restaurant=abo.restaurant, est_principal=True)
                .select_related("utilisateur").first()
            )
            if not asso or not asso.utilisateur.email:
                continue

            nom = "essai gratuit" if abo.est_essai() else "abonnement"
            if niveau == "expire":
                sujet = f"Votre {nom} MenuKlik est terminé"
                corps = f"Votre {nom} pour « {abo.restaurant.nom} » est terminé. L'accès à votre tableau de bord est suspendu et vos clients ne peuvent plus consulter votre menu."
            else:
                sujet = f"Votre {nom} MenuKlik se termine bientôt"
                corps = f"Votre {nom} pour « {abo.restaurant.nom} » se termine le {timezone.localtime(abo.date_expiration):%d/%m/%Y}."
            corps += "\n\nConnectez-vous à la rubrique Abonnement pour choisir une offre.\n\nL'équipe MenuKlik"

            try:
                send_mail(sujet, corps, getattr(settings, "DEFAULT_FROM_EMAIL", None),
                          [asso.utilisateur.email], fail_silently=False)
            except Exception:
                continue  # on réessaiera au prochain passage
            abo.dernier_rappel = niveau
            abo.save(update_fields=["dernier_rappel"])
from django.conf import settings
from datetime import timedelta
from django.utils import timezone
from .models import RestaurantUtilisateur

SEUIL_ALERTE_JOURS = 7



def maptiler_key(request):
    return {"maptiler_key": settings.MAPTILER_API_KEY}



def alerte_abonnement(request):
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated or user.is_superuser:
        return {}
    asso = (
        RestaurantUtilisateur.objects.filter(utilisateur=user)
        .select_related("restaurant__abonnement").first()
    )
    if asso is None or not asso.restaurant.actif:
        return {}
    abo = getattr(asso.restaurant, "abonnement", None)
    if abo is None or not abo.actif:
        return {}

    reste = abo.date_expiration - timezone.now()
    if reste <= timedelta(0):
        niveau = "expire"
    elif reste <= timedelta(days=SEUIL_ALERTE_JOURS):
        niveau = "bientot"
    else:
        return {}
    return {"alerte_abonnement": {
        "niveau": niveau,
        "jours": max(reste.days, 0),
        "essai": abo.est_essai(),
    }}

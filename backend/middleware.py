from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render

from .models import RestaurantTable, RestaurantUtilisateur

# Restent accessibles sans abonnement valide (vérifie les name= dans front_admin/urls.py)
URLS_ADMIN_EXEMPTEES = {
    "abonnement", "abonnement_recu", "historique_paiement",
    "deconnexion", "connexion", "inscription", "en_attente_activation",
}
# Côté client, le suivi/confirmation d'une commande déjà passée reste ouvert
URLS_CLIENT_EXEMPTEES = {"suivi", "confirmation"}


class AbonnementRequisMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        match = request.resolver_match
        if match is None:
            return None
        if match.app_name == "front_admin" and match.url_name not in URLS_ADMIN_EXEMPTEES:
            return self._verifier_admin(request)
        if match.app_name == "client" and match.url_name not in URLS_CLIENT_EXEMPTEES:
            return self._verifier_client(request, view_args, view_kwargs)
        return None

    def _verifier_admin(self, request):
        user = request.user
        if not user.is_authenticated or user.is_superuser:
            return None
        association = (
            RestaurantUtilisateur.objects.filter(utilisateur=user)
            .select_related("restaurant__abonnement").first()
        )
        if association is None:
            return None
        restaurant = association.restaurant
        # restaurant pas encore validé : c'est RestaurantActifRequiredMixin qui gère
        if not restaurant.actif or restaurant.abonnement_est_actif():
            return None
        if request.method != "GET" or request.headers.get("x-requested-with") == "XMLHttpRequest":
            return JsonResponse({"detail": "Abonnement inactif."}, status=403)
        abonnement = getattr(restaurant, "abonnement", None)
        if abonnement is None:
            texte = "Choisissez un essai gratuit ou un abonnement pour accéder à votre tableau de bord."
        elif abonnement.est_essai():
            texte = "Votre essai gratuit est terminé. Abonnez-vous pour continuer."
        else:
            texte = "Votre abonnement a expiré. Renouvelez-le pour continuer."
        messages.warning(request, texte)
        return redirect("front_admin:abonnement")

    def _verifier_client(self, request, view_args, view_kwargs):
        token = view_kwargs.get("token") or (view_args[0] if view_args else None)
        if token is None:
            return None
        table = (
            RestaurantTable.objects.filter(token=token)
            .select_related("restaurant__abonnement").first()
        )
        if table is None or table.restaurant.abonnement_est_actif():
            return None
        return render(request, "client/menu_indisponible.html",
                      {"restaurant": table.restaurant}, status=403)
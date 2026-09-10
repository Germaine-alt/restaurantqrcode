"""
Mixin partagé par les vues (templates) réservées à l'Administrateur, pour
imposer à la fois la connexion ET l'activation du restaurant par le Super
Administrateur (un compte inscrit reste inactif tant qu'il n'est pas validé).
"""
from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import redirect

from backend.models import RestaurantUtilisateur


class RestaurantActifRequiredMixin(LoginRequiredMixin):
    login_url = "front_admin:connexion"

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()

        association = (
            RestaurantUtilisateur.objects.filter(utilisateur=request.user)
            .select_related("restaurant")
            .first()
        )
        if association is None:
            return redirect("front_admin:connexion")
        if not association.restaurant.actif:
            return redirect("front_admin:en_attente_activation")

        # rend le restaurant directement disponible dans la vue (self.restaurant),
        # pour que chaque vue admin filtre systématiquement ses requêtes dessus
        self.restaurant = association.restaurant
        return super().dispatch(request, *args, **kwargs)
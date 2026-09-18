"""
Mixin partagé par les vues (templates) réservées à l'Administrateur, pour
imposer à la fois la connexion ET l'activation du restaurant par le Super
Administrateur (un compte inscrit reste inactif tant qu'il n'est pas validé).
"""
from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import redirect

from backend.models import Commande, RestaurantUtilisateur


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
            # Le compte est valide mais le restaurant n'est pas encore activé :
            # on ne le laisse pas dans le dashboard, on le déconnecte et on
            # explique la situation via un message flash sur la page de connexion.
            logout(request)
            messages.info(
                request,
                "Votre restaurant est encore en attente d'activation par notre équipe. "
                "Vous recevrez un e-mail dès que votre compte sera activé.",
            )
            return redirect("front_admin:connexion")

        # rend le restaurant directement disponible dans la vue (self.restaurant)
        # et dans le template (via get_context_data ci-dessous), pour que chaque
        # vue admin filtre systématiquement ses requêtes dessus
        self.restaurant = association.restaurant
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        # disponible sur toutes les vues à base de gabarit (TemplateView,
        # ListView, CreateView, UpdateView...) : la sidebar du dashboard
        # affiche {{ restaurant.nom }} sans que chaque vue ait à le répéter
        context = super().get_context_data(**kwargs)
        context.setdefault("restaurant", self.restaurant)
        # requête légère (juste un count), affichée comme badge sur la cloche
        # de la topbar, sur toutes les pages du dashboard
        context.setdefault(
            "notifications_count",
            Commande.objects.filter(
                restaurant=self.restaurant, statut=Commande.Statut.EN_ATTENTE
            ).count(),
        )
        return context
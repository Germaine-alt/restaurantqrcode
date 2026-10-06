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

from django.urls import reverse, reverse_lazy
from django.utils.http import url_has_allowed_host_and_scheme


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

        # dans get_context_data
        en_attente = (
            Commande.objects.visibles_restaurant()
            .filter(restaurant=self.restaurant, statut=Commande.Statut.EN_ATTENTE)
            .count()
        )
        context.setdefault("nombre_en_attente", en_attente)
        context.setdefault("notifications_count", en_attente)
        return context



class ErreursFormulaireMixin:
    """
    Renvoie les erreurs d'un formulaire de modale via le système de messages,
    et sait revenir à la page d'où vient la soumission (liste OU fiche produit)
    grâce au champ caché "next".
    """
 
    def url_retour(self):
        suivant = self.request.POST.get("next", "")
        if suivant and url_has_allowed_host_and_scheme(
            suivant,
            allowed_hosts={self.request.get_host()},
            require_https=self.request.is_secure(),
        ):
            return suivant
        return reverse("front_admin:produits")
 
    def form_invalid(self, form):
        for field, errors in form.errors.items():
            for error in errors:
                prefix = "" if field == "__all__" else f"{form.fields[field].label} : "
                messages.error(self.request, f"{prefix}{error}")
        return redirect(self.url_retour())

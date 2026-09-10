# Create your views here.
"""
Vues d'inscription, de connexion et de déconnexion pour l'Administrateur (restaurant).
"""
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.views.generic import CreateView, TemplateView
from django.core.mail import send_mail
from django.conf import settings

from backend.models import RestaurantUtilisateur

from .forms import ConnexionAdminForm, InscriptionAdminForm
from .mixins import RestaurantActifRequiredMixin



class InscriptionAdminView(CreateView):
    """
    Inscription d'un nouvel administrateur + restaurant. Le compte est créé
    mais le restaurant reste inactif tant que le Super Administrateur ne l'a
    pas validé (section 3.2) : l'admin est redirigé vers la page d'attente.
    """
    form_class = InscriptionAdminForm
    template_name = "front_admin/inscription.html"
    success_url = reverse_lazy("front_admin:en_attente_activation")

    def form_valid(self, form):
        response = super().form_valid(form)
        # connexion automatique après inscription, pour que l'admin voie
        # immédiatement l'état "en attente d'activation" de son restaurant


        # Récupération des données nettoyées du formulaire
        data = form.cleaned_data

        # Envoi de l'e-mail de notification
        subject = f"Nouvelle inscription du restaurant {data.get('nom_restaurant') or 'Non renseigné'}"
        body = (
            f"Nom : {data.get('nom', self.object.get_full_name() or self.object.username)}\n"
            f"Restaurant : {data.get('nom_restaurant') or 'Non renseigné'}\n"
            f"E-mail : {data.get('email', self.object.email)}\n\n"
        )
        
        send_mail(
            subject=subject,
            message=body,
            from_email=getattr(settings, "EMAIL_HOST_USER", None),
            recipient_list=[getattr(settings, "CONTACT_EMAIL", "germainetchalla@gmail.com")],
            fail_silently=False,  # Mettre True en production si vous ne voulez pas bloquer l'utilisateur en cas d'erreur SMTP
        )

        # Connexion automatique après inscription
        login(self.request, self.object)
        return response


class ConnexionAdminView(LoginView):
    """Connexion standard par session Django (cf. section 4 : Auth Django par session)."""
    template_name = "front_admin/connexion.html"
    authentication_form = ConnexionAdminForm

    def get_success_url(self):
        return reverse_lazy("front_admin:tableau_de_bord")


@login_required
def deconnexion(request):
    logout(request)
    return redirect("front_admin:connexion")


@login_required
def en_attente_activation(request):
    """
    Page affichée à un admin dont le restaurant n'est pas encore activé.
    Si le restaurant vient d'être activé, on redirige directement vers le
    tableau de bord plutôt que de laisser l'admin bloqué sur cette page.
    """
    association = (
        RestaurantUtilisateur.objects.filter(utilisateur=request.user)
        .select_related("restaurant")
        .first()
    )
    if association and association.restaurant.actif:
        return redirect("front_admin:tableau_de_bord")
    return render(request, "front_admin/en_attente_activation.html", {"association": association})


class TableauDeBordView(RestaurantActifRequiredMixin, TemplateView):
    """
    Point d'entrée protégé (connexion + restaurant activé). Contenu réel
    (commandes en temps réel, statistiques...) à compléter séparément :
    self.restaurant est déjà disponible grâce à RestaurantActifRequiredMixin.
    """
    template_name = "front_admin/tableau_de_bord.html"
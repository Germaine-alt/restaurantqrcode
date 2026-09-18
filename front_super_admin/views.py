"""
Vues du Super Administrateur : authentification, vue globale des
restaurants, gestion des comptes admin, abonnements, statistiques,
notifications, et messages reçus depuis le formulaire de contact du site
vitrine.
"""
from collections import Counter
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.views import LoginView
from django.db.models import Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.views import View
from django.views.generic import CreateView, ListView, TemplateView

from backend.forms import AbonnementForm
from backend.models import (
    Abonnement,
    MessageContact,
    Paiement,
    Restaurant,
    RestaurantUtilisateur,
)

from .forms import ConnexionSuperAdminForm, SuperAdminCreationForm
from .mixins import SuperAdminRequiredMixin
from .utils import generer_mot_de_passe_temporaire

# ---------------------------------------------------------------------------
# Authentification
# ---------------------------------------------------------------------------

class ConnexionSuperAdminView(LoginView):
    template_name = "front_super_admin/connexion.html"
    authentication_form = ConnexionSuperAdminForm

    def get_success_url(self):
        return reverse_lazy("front_super_admin:tableau_de_bord")


def deconnexion(request):
    logout(request)
    return render(request, "front_super_admin/deconnexion.html")


# ---------------------------------------------------------------------------
# Tableau de bord
# ---------------------------------------------------------------------------

class TableauDeBordView(SuperAdminRequiredMixin, TemplateView):
    """Vue globale de tous les restaurants inscrits (section 3.3)."""
    template_name = "front_super_admin/tableau_de_bord.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        maintenant = timezone.now()
        debut_mois = maintenant.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

        restaurants = list(
            Restaurant.objects.all().select_related("abonnement").order_by("-date_creation")
        )

        # --- Comptes restaurants (statut à 3 états, cf. Restaurant.statut_compte) ---
        compteur_statuts = Counter(r.statut_compte() for r in restaurants)
        context["total_restaurants"] = len(restaurants)
        context["restaurants_actifs"] = compteur_statuts.get("actif", 0)
        context["restaurants_en_attente"] = compteur_statuts.get("en_attente", 0)
        context["restaurants_suspendus"] = compteur_statuts.get("suspendu", 0)

        # --- Comptes admin (un par restaurant, principal) ---
        associations_principales = RestaurantUtilisateur.objects.filter(
            est_principal=True
        ).select_related("utilisateur")
        context["total_admins"] = associations_principales.count()
        context["admins_actifs"] = associations_principales.filter(utilisateur__is_active=True).count()
        context["admins_desactives"] = associations_principales.filter(utilisateur__is_active=False).count()

        # --- Abonnements ---
        abonnements_actifs = Abonnement.objects.filter(actif=True)
        context["abonnements_actifs"] = abonnements_actifs.count()
        context["nombre_mensuel"] = abonnements_actifs.filter(type_abonnement=Abonnement.TypeAbonnement.MENSUEL).count()
        context["nombre_annuel"] = abonnements_actifs.filter(type_abonnement=Abonnement.TypeAbonnement.ANNUEL).count()
        context["revenus_abonnements_actifs"] = abonnements_actifs.aggregate(total=Sum("montant"))["total"] or 0

        abonnements_expirant_bientot = abonnements_actifs.filter(
            date_expiration__gte=maintenant, date_expiration__lte=maintenant + timedelta(days=7)
        ).count()
        context["abonnements_expirant_bientot"] = abonnements_expirant_bientot

        # --- Revenus des abonnements sur 30 jours (réel, basé sur les paiements réussis) ---
        paiements_abonnement_reussis = Paiement.objects.filter(
            abonnement__isnull=False, statut=Paiement.Statut.REUSSI
        )
        fenetre_actuelle = paiements_abonnement_reussis.filter(
            date_creation__gte=maintenant - timedelta(days=30)
        ).aggregate(total=Sum("montant"))["total"] or 0
        fenetre_precedente = paiements_abonnement_reussis.filter(
            date_creation__gte=maintenant - timedelta(days=60),
            date_creation__lt=maintenant - timedelta(days=30),
        ).aggregate(total=Sum("montant"))["total"] or 0
        context["revenus_30_jours"] = fenetre_actuelle
        if fenetre_precedente:
            context["evolution_revenus_pourcent"] = round(
                (fenetre_actuelle - fenetre_precedente) / fenetre_precedente * 100
            )
        else:
            context["evolution_revenus_pourcent"] = None

        # --- Répartition des abonnements pour le donut (statut affiché, sur le total des restaurants) ---
        total = len(restaurants) or 1
        repartition = [
            {"label": "Mensuel", "valeur": context["nombre_mensuel"]},
            {"label": "Annuel", "valeur": context["nombre_annuel"]},
            {"label": "En attente", "valeur": context["restaurants_en_attente"]},
            {"label": "Suspendu", "valeur": context["restaurants_suspendus"]},
        ]
        for part in repartition:
            part["pourcent"] = round(part["valeur"] / total * 100)
        context["repartition_abonnements"] = repartition

        # --- Évolution des inscriptions sur les 9 derniers mois (cumulé) ---
        mois_labels = []
        total_cumule = []
        actifs_cumule = []
        premier_mois = (debut_mois - timedelta(days=30 * 8)).replace(day=1)
        curseur = premier_mois
        for _ in range(9):
            fin_mois = (curseur.replace(day=28) + timedelta(days=4)).replace(day=1)
            mois_labels.append(curseur.strftime("%b").capitalize())
            total_cumule.append(sum(1 for r in restaurants if r.date_creation < fin_mois))
            actifs_cumule.append(
                sum(1 for r in restaurants if r.date_creation < fin_mois and r.statut_compte() == "actif")
            )
            curseur = fin_mois
        context["evolution_labels"] = mois_labels
        context["evolution_total"] = total_cumule
        context["evolution_actifs"] = actifs_cumule

        # --- Répartition par ville (top 4 + "Autres") ---
        compteur_villes = Counter((r.ville or "Non renseigné") for r in restaurants)
        villes_triees = compteur_villes.most_common()
        top_villes = villes_triees[:4]
        reste = sum(v for _, v in villes_triees[4:])
        if reste:
            top_villes.append(("Autres", reste))
        max_ville = max((v for _, v in top_villes), default=1) or 1
        context["repartition_villes"] = [
            {"nom": nom, "valeur": valeur, "pourcent_barre": round(valeur / max_ville * 100)}
            for nom, valeur in top_villes
        ]

        context["messages_non_lus"] = MessageContact.objects.filter(lu=False).count()
        context["derniers_restaurants"] = restaurants[:5]
        return context


# ---------------------------------------------------------------------------
# Restaurants
# ---------------------------------------------------------------------------

class RestaurantsListView(SuperAdminRequiredMixin, ListView):
    """Informations de tous les restaurants inscrits, activés ou non (section 3.3)."""
    template_name = "front_super_admin/restaurants.html"
    context_object_name = "restaurants"

    def get_queryset(self):
        return (
            Restaurant.objects.all()
            .prefetch_related("utilisateurs__utilisateur")
            .select_related("abonnement")
            .order_by("-date_creation")
        )


class RestaurantToggleActifView(SuperAdminRequiredMixin, View):
    """Activation / désactivation d'un compte restaurant (section 3.3)."""

    def post(self, request, pk):
        restaurant = get_object_or_404(Restaurant, pk=pk)
        restaurant.actif = not restaurant.actif
        restaurant.save(update_fields=["actif"])
        etat = "activé" if restaurant.actif else "désactivé"
        messages.success(request, f"Le restaurant « {restaurant.nom} » a été {etat}.")
        return redirect("front_super_admin:restaurants")


# ---------------------------------------------------------------------------
# Utilisateurs (comptes admin)
# ---------------------------------------------------------------------------

class UtilisateursView(SuperAdminRequiredMixin, CreateView):
    """
    Création d'un compte admin (restaurant) par le Super Administrateur,
    et liste des comptes existants avec réinitialisation de mot de passe
    (section 3.3).
    """
    form_class = SuperAdminCreationForm
    template_name = "front_super_admin/utilisateurs.html"
    success_url = reverse_lazy("front_super_admin:utilisateurs")

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, f"Compte admin créé pour « {form.cleaned_data['nom_restaurant']} ».")
        return response

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["associations"] = (
            RestaurantUtilisateur.objects.filter(est_principal=True)
            .select_related("utilisateur", "restaurant")
            .order_by("restaurant__nom")
        )
        return context


class UtilisateurResetPasswordView(SuperAdminRequiredMixin, View):
    """
    Réinitialisation de mot de passe (section 3.3) sans envoi d'e-mail :
    génère un mot de passe temporaire affiché une seule fois, à communiquer
    vous-même à l'admin concerné.
    """

    def post(self, request, pk):
        association = get_object_or_404(
            RestaurantUtilisateur.objects.select_related("utilisateur", "restaurant"), pk=pk
        )
        nouveau_mot_de_passe = generer_mot_de_passe_temporaire()
        association.utilisateur.set_password(nouveau_mot_de_passe)
        association.utilisateur.save(update_fields=["password"])
        messages.success(
            request,
            f"Nouveau mot de passe pour {association.utilisateur.username} "
            f"({association.restaurant.nom}) : {nouveau_mot_de_passe} — "
            "communiquez-le en toute sécurité, il ne sera plus affiché.",
        )
        return redirect("front_super_admin:utilisateurs")


# ---------------------------------------------------------------------------
# Abonnements
# ---------------------------------------------------------------------------

class AbonnementsListView(SuperAdminRequiredMixin, ListView):
    """
    Type (mensuel/annuel), date d'expiration - la désactivation automatique
    en cas de non-paiement se fait via Abonnement.est_expire() côté
    consultation (section 3.3) ; ici, la vue de gestion manuelle.
    """
    template_name = "front_super_admin/abonnements.html"
    context_object_name = "restaurants"

    def get_queryset(self):
        return Restaurant.objects.select_related("abonnement").order_by("nom")


class AbonnementGererView(SuperAdminRequiredMixin, View):
    """Une seule vue pour créer OU modifier l'abonnement d'un restaurant (relation 1-1)."""

    def get(self, request, restaurant_pk):
        restaurant = get_object_or_404(Restaurant, pk=restaurant_pk)
        form = AbonnementForm(instance=getattr(restaurant, "abonnement", None))
        return render(
            request,
            "front_super_admin/abonnement_form.html",
            {
                "form": form,
                "restaurant": restaurant,
                "messages_non_lus": MessageContact.objects.filter(lu=False).count(),
            },
        )

    def post(self, request, restaurant_pk):
        restaurant = get_object_or_404(Restaurant, pk=restaurant_pk)
        form = AbonnementForm(request.POST, instance=getattr(restaurant, "abonnement", None))
        if form.is_valid():
            abonnement = form.save(commit=False)
            abonnement.restaurant = restaurant
            abonnement.save()
            messages.success(request, f"Abonnement mis à jour pour « {restaurant.nom} ».")
            return redirect("front_super_admin:abonnements")
        return render(
            request,
            "front_super_admin/abonnement_form.html",
            {
                "form": form,
                "restaurant": restaurant,
                "messages_non_lus": MessageContact.objects.filter(lu=False).count(),
            },
        )


# ---------------------------------------------------------------------------
# Statistiques
# ---------------------------------------------------------------------------

class StatistiqueView(SuperAdminRequiredMixin, TemplateView):
    """Statistiques globales de la plateforme (section 3.3)."""
    template_name = "front_super_admin/statistic.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        restaurants = Restaurant.objects.all()
        context["total_restaurants"] = restaurants.count()
        context["restaurants_actifs"] = restaurants.filter(actif=True).count()

        abonnements_actifs = Abonnement.objects.filter(actif=True)
        context["revenus_abonnements"] = abonnements_actifs.aggregate(total=Sum("montant"))["total"] or 0
        context["nombre_mensuel"] = abonnements_actifs.filter(type_abonnement="MENSUEL").count()
        context["nombre_annuel"] = abonnements_actifs.filter(type_abonnement="ANNUEL").count()
        return context


# ---------------------------------------------------------------------------
# Notifications (calculées à la volée - pas de journal d'activité persistant)
# ---------------------------------------------------------------------------

class NotificationView(SuperAdminRequiredMixin, TemplateView):
    """
    Limite connue : il n'existe pas encore de journal d'activité persistant,
    donc "quand j'active/désactive un compte" n'est PAS reconstituable ici -
    seuls les événements déductibles des données actuelles le sont (nouvelles
    inscriptions, nouveaux abonnements, abonnements qui se terminent/sont
    terminés, nouveaux messages). Un modèle JournalActivite serait nécessaire
    pour couvrir le reste.
    """
    template_name = "front_super_admin/notification.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        maintenant = timezone.now()
        notifications = []

        recents = Restaurant.objects.filter(date_creation__gte=maintenant - timedelta(days=14))
        for restaurant in recents:
            notifications.append({
                "type": "info",
                "texte": f"Nouvelle inscription : {restaurant.nom}",
                "date": restaurant.date_creation,
            })

        for abonnement in Abonnement.objects.select_related("restaurant").filter(
            date_debut__gte=maintenant - timedelta(days=14)
        ):
            notifications.append({
                "type": "info",
                "texte": f"Nouvel abonnement {abonnement.get_type_abonnement_display().lower()} : {abonnement.restaurant.nom}",
                "date": abonnement.date_debut,
            })

        for abonnement in Abonnement.objects.select_related("restaurant").filter(actif=True):
            if abonnement.date_expiration < maintenant:
                notifications.append({
                    "type": "avertissement",
                    "texte": f"Abonnement expiré : {abonnement.restaurant.nom}",
                    "date": abonnement.date_expiration,
                })
            elif abonnement.date_expiration < maintenant + timedelta(days=7):
                notifications.append({
                    "type": "avertissement",
                    "texte": f"Abonnement bientôt expiré : {abonnement.restaurant.nom}",
                    "date": abonnement.date_expiration,
                })

        for message_contact in MessageContact.objects.filter(lu=False)[:10]:
            notifications.append({
                "type": "info",
                "texte": f"Nouveau message de {message_contact.nom}",
                "date": message_contact.date_envoi,
            })

        notifications.sort(key=lambda n: n["date"], reverse=True)
        context["notifications"] = notifications
        return context


# ---------------------------------------------------------------------------
# Messages du formulaire de contact
# ---------------------------------------------------------------------------

class ListeMessagesContactView(SuperAdminRequiredMixin, ListView):
    template_name = "front_super_admin/liste_messages.html"
    context_object_name = "messages_recus"
    queryset = MessageContact.objects.all()  # déjà trié par Meta.ordering


class DetailMessageContactView(SuperAdminRequiredMixin, View):
    def get(self, request, pk):
        message_recu = get_object_or_404(MessageContact, pk=pk)
        if not message_recu.lu:
            message_recu.lu = True
            message_recu.save(update_fields=["lu"])
        return render(request, "front_super_admin/detail_message_contact.html", {"message": message_recu})
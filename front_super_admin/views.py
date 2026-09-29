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
from django.core.paginator import Paginator

from urllib.parse import quote
from django.urls import NoReverseMatch
from django.utils.dateparse import parse_date
from django.utils.http import url_has_allowed_host_and_scheme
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
        context["nombre_essai"] = abonnements_actifs.filter(type_abonnement=Abonnement.TypeAbonnement.ESSAI).count()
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
            {"label": "Essai", "valeur": context["nombre_essai"]},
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

LIBELLES_STATUT = {"actif": "Actif", "en_attente": "En attente", "suspendu": "Suspendu"}


class RestaurantsListView(SuperAdminRequiredMixin, TemplateView):
    """Tous les restaurants inscrits, avec stats, filtres, pagination et panneau de détails (section 3.3)."""
    template_name = "front_super_admin/restaurants.html"
    par_page = 10

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        get = self.request.GET

        restaurants = list(
            Restaurant.objects.select_related("abonnement")
            .prefetch_related("utilisateurs__utilisateur", "galerie")
            .order_by("-date_creation")
        )
        for r in restaurants:
            liens = list(r.utilisateurs.all())
            r.admin = next((l for l in liens if l.est_principal), liens[0] if liens else None)
            r.statut = r.statut_compte()
            r.statut_libelle = LIBELLES_STATUT[r.statut]
            r.photos = list(r.galerie.all())
            r.banniere = r.photos[0] if r.photos else None

        # --- Cartes de stats (toujours sur l'ensemble, pas sur la sélection filtrée) ---
        compteur = Counter(r.statut for r in restaurants)
        context["total_restaurants"] = len(restaurants)
        context["restaurants_actifs"] = compteur.get("actif", 0)
        context["restaurants_en_attente"] = compteur.get("en_attente", 0)
        context["restaurants_suspendus"] = compteur.get("suspendu", 0)

        # --- Filtres ---
        q = get.get("q", "").strip().lower()
        ville = get.get("ville", "")
        cuisine = get.get("cuisine", "")
        statut = get.get("statut", "")

        def correspond(r):
            if ville and r.ville != ville:
                return False
            if cuisine and r.type_cuisine != cuisine:
                return False
            if statut and r.statut != statut:
                return False
            if q:
                admin = r.admin.utilisateur if r.admin else None
                champs = [r.nom, r.ville, r.telephone,
                          admin.email if admin else "", admin.username if admin else ""]
                if not any(q in (c or "").lower() for c in champs):
                    return False
            return True

        filtres = [r for r in restaurants if correspond(r)]
        paginator = Paginator(filtres, self.par_page)
        page_obj = paginator.get_page(get.get("page"))

        params = get.copy()
        params.pop("page", None)

        context.update({
            "page_obj": page_obj,
            "restaurants": page_obj.object_list,
            "qs": params.urlencode(),
            "villes": sorted({r.ville for r in restaurants if r.ville}),
            "cuisines": sorted({r.type_cuisine for r in restaurants if r.type_cuisine}),
            "filtre_q": get.get("q", ""),
            "filtre_ville": ville,
            "filtre_cuisine": cuisine,
            "filtre_statut": statut,
        })
        return context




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
        messages.success(
            self.request,
            f"Compte admin créé pour « {form.cleaned_data['nom_restaurant']} ». "
            f"Mot de passe temporaire pour {form.cleaned_data['username']} : "
            f"{form.mot_de_passe_temporaire} — communiquez-le en toute sécurité, "
            "il ne sera plus affiché.",
        )
        return response

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        queryset = (
            RestaurantUtilisateur.objects.filter(est_principal=True)
            .select_related("utilisateur", "restaurant")
            .order_by("restaurant__nom")
        )
        paginator = Paginator(queryset, 5)
        page_obj = paginator.get_page(self.request.GET.get("page"))
        context["associations"] = page_obj
        context["page_obj"] = page_obj
        context["total_comptes"] = paginator.count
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

LIBELLES_STATUT_ABO = {
    "actif": "Actif",
    "bientot": "Expire bientôt",
    "expire": "Expiré",
    "desactive": "Désactivé",
    "aucun": "Aucun",
}


def statut_abonnement(abonnement, maintenant):
    """actif / bientot (≤ 7 jours) / expire / desactive (coupé à la main) / aucun."""
    if abonnement is None:
        return "aucun"
    if abonnement.date_expiration < maintenant:
        return "expire"
    if not abonnement.actif:
        return "desactive"
    if abonnement.date_expiration <= maintenant + timedelta(days=7):
        return "bientot"
    return "actif"


def _abonnement_vers_dict(abo):
    """Valeurs de l'abonnement pour pré-remplir le modal (clés = noms des champs du formulaire)."""
    if abo is None:
        return None

    def local(d):
        return timezone.localtime(d).strftime("%Y-%m-%dT%H:%M")

    return {
        "type_abonnement": abo.type_abonnement,
        "montant": int(abo.montant),
        "mode_paiement": abo.mode_paiement,
        "date_debut": local(abo.date_debut),
        "date_expiration": local(abo.date_expiration),
        "actif": abo.actif,
        "essai_utilise": abo.essai_utilise,
    }


class AbonnementsListView(SuperAdminRequiredMixin, TemplateView):
    """Gestion des abonnements : stats, filtres, tableau paginé + panneau de détails."""
    template_name = "front_super_admin/abonnements.html"
    par_page = 10

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        get = self.request.GET
        maintenant = timezone.now()
        debut_mois = maintenant.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

        restaurants = list(
            Restaurant.objects.select_related("abonnement")
            .prefetch_related("abonnement__paiements", "utilisateurs__utilisateur")
            .order_by("nom")
        )
        for r in restaurants:
            r.abo = getattr(r, "abonnement", None)
            r.ab_statut = statut_abonnement(r.abo, maintenant)
            r.ab_libelle = LIBELLES_STATUT_ABO[r.ab_statut]
            r.couleur_idx = r.pk % 5
            liens = list(r.utilisateurs.all())
            lien = next((l for l in liens if l.est_principal), liens[0] if liens else None)
            r.admin_email = lien.utilisateur.email if lien else ""
            if r.abo:
                r.jours_restants = max((r.abo.date_expiration - maintenant).days, 0)
                r.paiements_liste = sorted(
                    r.abo.paiements.all(), key=lambda p: p.date_creation, reverse=True
                )[:5]
            else:
                r.jours_restants = None
                r.paiements_liste = []

        # --- Cartes de stats (toujours sur l'ensemble) ---
        compteur = Counter(r.ab_statut for r in restaurants)
        total = len(restaurants)
        actifs = compteur.get("actif", 0) + compteur.get("bientot", 0)
        context.update({
            "total_restaurants": total,
            "nouveaux_ce_mois": sum(1 for r in restaurants if r.date_creation >= debut_mois),
            "abonnements_actifs": actifs,
            "pourcent_actifs": round(actifs / total * 100) if total else 0,
            "abonnements_bientot": compteur.get("bientot", 0),
            "abonnements_expires": compteur.get("expire", 0),
            "restaurants_sans_abonnement": [r for r in restaurants if r.abo is None],
            # modal créer / modifier
            "abonnement_form": AbonnementForm(),
            "abonnements_json": {
                str(r.pk): {"nom": r.nom, "abo": _abonnement_vers_dict(r.abo)}
                for r in restaurants
            },
        })

        # --- Filtres ---
        q = get.get("q", "").strip().lower()
        statut = get.get("statut", "")
        formule = get.get("formule", "")
        periode = get.get("periode", "")

        def correspond(r):
            if statut and r.ab_statut != statut:
                return False
            if formule and (r.abo is None or r.abo.type_abonnement != formule):
                return False
            if periode:
                if r.abo is None or not (
                    maintenant <= r.abo.date_expiration <= maintenant + timedelta(days=int(periode))
                ):
                    return False
            if q and q not in f"{r.nom} {r.admin_email}".lower():
                return False
            return True

        filtres = [r for r in restaurants if correspond(r)]
        page_obj = Paginator(filtres, self.par_page).get_page(get.get("page"))

        params = get.copy()
        params.pop("page", None)

        context.update({
            "page_obj": page_obj,
            "lignes": page_obj.object_list,
            "qs": params.urlencode(),
            "filtre_q": get.get("q", ""),
            "filtre_statut": statut,
            "filtre_formule": formule,
            "filtre_periode": periode,
            "statuts_choices": LIBELLES_STATUT_ABO,
            "formules_choices": Abonnement.TypeAbonnement.choices,
        })
        return context


class AbonnementProlongerView(SuperAdminRequiredMixin, View):
    """Prolonge d'une durée de formule (10 j essai / 30 j mensuel / 365 j annuel) et réactive."""

    def post(self, request, restaurant_pk):
        restaurant = get_object_or_404(Restaurant.objects.select_related("abonnement"), pk=restaurant_pk)
        abonnement = getattr(restaurant, "abonnement", None)
        if abonnement is None:
            messages.error(request, f"« {restaurant.nom} » n'a pas encore d'abonnement.")
            return redirect("front_super_admin:abonnements")
        base = max(abonnement.date_expiration, timezone.now())
        abonnement.date_expiration = base + timedelta(days=abonnement.duree_totale_jours())
        abonnement.actif = True
        abonnement.dernier_rappel = ""  # permet de renvoyer les rappels d'expiration
        abonnement.save(update_fields=["date_expiration", "actif", "dernier_rappel"])
        messages.success(
            request,
            f"Abonnement de « {restaurant.nom} » prolongé jusqu'au "
            f"{abonnement.date_expiration:%d/%m/%Y}.",
        )
        return redirect("front_super_admin:abonnements")


class AbonnementToggleView(SuperAdminRequiredMixin, View):
    """Active / désactive manuellement l'abonnement d'un restaurant."""

    def post(self, request, restaurant_pk):
        restaurant = get_object_or_404(Restaurant.objects.select_related("abonnement"), pk=restaurant_pk)
        abonnement = getattr(restaurant, "abonnement", None)
        if abonnement is None:
            messages.error(request, f"« {restaurant.nom} » n'a pas encore d'abonnement.")
        else:
            abonnement.actif = not abonnement.actif
            abonnement.save(update_fields=["actif"])
            etat = "activé" if abonnement.actif else "désactivé"
            messages.success(request, f"L'abonnement de « {restaurant.nom} » a été {etat}.")
        return redirect("front_super_admin:abonnements")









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
        else:
            for champ, erreurs in form.errors.items():
                label = form.fields[champ].label if champ in form.fields else ""
                prefixe = f"{label} : " if label else ""
                messages.error(request, f"{restaurant.nom} — {prefixe}{' '.join(erreurs)}")
        return redirect("front_super_admin:abonnements")



# ---------------------------------------------------------------------------
# Notifications (calculées à la volée - pas de journal d'activité persistant)
# ---------------------------------------------------------------------------

 
LIBELLES_TYPE_NOTIF = {
    "info": "Information",
    "succes": "Succès",
    "avertissement": "Avertissement",
    "erreur": "Erreur",
}
ICONE_NOTIF = {"info": "info", "succes": "check", "avertissement": "alert", "erreur": "x"}


def _lien(nom_url, *args, query=""):
    """URL du super admin, ou '' si le nom de route n'existe pas (le menu ••• est alors masqué)."""
    try:
        return reverse(f"front_super_admin:{nom_url}", args=args) + query
    except NoReverseMatch:
        return ""


def _montant(valeur):
    return f"{int(valeur):,}".replace(",", " ")


class NotificationView(SuperAdminRequiredMixin, TemplateView):
    """
    Notifications calculées à la volée (pas de journal d'activité persistant).
    Limite connue : "j'active/désactive un compte" n'est PAS reconstituable ici -
    seuls les événements déductibles des données actuelles le sont
    (inscriptions, abonnements, paiements d'abonnement, messages). Un modèle
    JournalActivite serait nécessaire pour couvrir le reste.
    """
    template_name = "front_super_admin/notification.html"
    par_page = 10
    fenetre_jours = 30

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        get = self.request.GET
        maintenant = timezone.now()
        depuis = maintenant - timedelta(days=self.fenetre_jours)
        notifications = []

        def ajouter(type_, titre, texte, date, lien=""):
            notifications.append({
                "type": type_,
                "type_libelle": LIBELLES_TYPE_NOTIF[type_],
                "icone": ICONE_NOTIF[type_],
                "titre": titre,
                "texte": texte,
                "date": date,
                "lien": lien,
            })

        # --- Nouvelles inscriptions ---
        for restaurant in Restaurant.objects.filter(date_creation__gte=depuis):
            ajouter(
                "info", "Nouveau restaurant inscrit",
                f"Le restaurant « {restaurant.nom} » a été inscrit sur la plateforme.",
                restaurant.date_creation,
                _lien("restaurants", query=f"?q={quote(restaurant.nom)}"),
            )

        # --- Nouveaux abonnements ---
        for abonnement in Abonnement.objects.select_related("restaurant").filter(
            date_debut__gte=depuis, date_debut__lte=maintenant
        ):
            ajouter(
                "succes", "Nouvel abonnement",
                f"Un abonnement {abonnement.get_type_abonnement_display().lower()} "
                f"a démarré pour « {abonnement.restaurant.nom} ».",
                abonnement.date_debut,
                _lien("abonnements", query=f"?q={quote(abonnement.restaurant.nom)}"),
            )

        # --- Abonnements expirés / bientôt expirés (encore marqués actifs) ---
        for abonnement in Abonnement.objects.select_related("restaurant").filter(actif=True):
            lien = _lien("abonnements", query=f"?q={quote(abonnement.restaurant.nom)}")
            if abonnement.date_expiration < maintenant:
                ajouter(
                    "erreur", "Abonnement expiré",
                    f"L'abonnement de « {abonnement.restaurant.nom} » a expiré le "
                    f"{timezone.localtime(abonnement.date_expiration):%d/%m/%Y}.",
                    abonnement.date_expiration, lien,
                )
            elif abonnement.date_expiration < maintenant + timedelta(days=7):
                jours = (abonnement.date_expiration - maintenant).days
                delai = f"dans {jours} jour{'s' if jours > 1 else ''}" if jours else "dans moins de 24 h"
                ajouter(
                    "avertissement", "Expiration d'abonnement",
                    f"L'abonnement de « {abonnement.restaurant.nom} » expire {delai} "
                    f"({timezone.localtime(abonnement.date_expiration):%d/%m/%Y}).",
                    abonnement.date_expiration, lien,
                )

        # --- Paiements d'abonnement (réussis / échoués) ---
        for paiement in Paiement.objects.select_related("abonnement__restaurant").filter(
            abonnement__isnull=False, date_creation__gte=depuis
        ).exclude(statut=Paiement.Statut.EN_ATTENTE):
            nom = paiement.abonnement.restaurant.nom
            lien = _lien("abonnements", query=f"?q={quote(nom)}")
            date = paiement.date_paiement or paiement.date_creation
            if paiement.statut == Paiement.Statut.REUSSI:
                ajouter("succes", "Paiement reçu",
                        f"Paiement de {_montant(paiement.montant)} FCFA reçu pour l'abonnement de « {nom} ».",
                        date, lien)
            else:
                ajouter("erreur", "Échec de paiement",
                        f"Le paiement de l'abonnement de « {nom} » a échoué.", date, lien)

        # --- Messages non lus ---
        for message_contact in MessageContact.objects.filter(lu=False)[:10]:
            ajouter(
                "info", "Nouveau message",
                f"Vous avez reçu un nouveau message de la part de « {message_contact.nom} ».",
                message_contact.date_envoi,
                # adapte le nom de route si ta page de détail s'appelle autrement
                _lien("detail_message", message_contact.pk),
            )

        notifications.sort(key=lambda n: n["date"], reverse=True)

        # --- Cartes de stats (toujours sur l'ensemble) ---
        compteur = Counter(n["type"] for n in notifications)
        context.update({
            "total_notifications": len(notifications),
            "nb_infos": compteur.get("info", 0) + compteur.get("succes", 0),
            "nb_avertissements": compteur.get("avertissement", 0),
            "nb_erreurs": compteur.get("erreur", 0),
        })

        # --- Filtres ---
        q = get.get("q", "").strip().lower()
        type_ = get.get("type", "")
        periode = get.get("periode", "")

        def correspond(n):
            if type_ and n["type"] != type_:
                return False
            if periode and n["date"] < maintenant - timedelta(days=int(periode)):
                return False
            if q and q not in f"{n['titre']} {n['texte']}".lower():
                return False
            return True

        page_obj = Paginator([n for n in notifications if correspond(n)], self.par_page).get_page(get.get("page"))
        params = get.copy()
        params.pop("page", None)

        context.update({
            "page_obj": page_obj,
            "notifications": page_obj.object_list,
            "qs": params.urlencode(),
            "filtre_q": get.get("q", ""),
            "filtre_type": type_,
            "filtre_periode": periode,
            "types_choices": LIBELLES_TYPE_NOTIF,
            "fenetre_jours": self.fenetre_jours,
        })
        return context


# ---------------------------------------------------------------------------
# Messages du formulaire de contact
# ---------------------------------------------------------------------------


def _premier_lien(noms, *args):
    """Premier nom de route qui existe parmi `noms` ('' sinon)."""
    for nom in noms:
        lien = _lien(nom, *args)
        if lien:
            return lien
    return ""


class ListeMessagesContactView(SuperAdminRequiredMixin, TemplateView):
    """Messages reçus depuis le formulaire de contact : stats, filtres, liste paginée + détail."""
    template_name = "front_super_admin/liste_messages.html"
    par_page = 10

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        get = self.request.GET

        tous = list(MessageContact.objects.all())  # déjà trié par Meta.ordering (récents d'abord)

        # MessageContact.restaurant est un texte libre : on rapproche par nom pour récupérer le logo
        logos = {r.nom.strip().lower(): r.logo for r in Restaurant.objects.only("nom", "logo") if r.logo}
        for m in tous:
            nom = (m.restaurant or "").strip()
            m.logo = logos.get(nom.lower())
            m.couleur_idx = sum(ord(c) for c in nom) % 5
            # adapte la liste si ta route de détail porte un autre nom
            m.lien_detail = _premier_lien(
                ["detail_message", "detail_message_contact", "message_detail"], m.pk
            )

        # --- Cartes de stats (toujours sur l'ensemble) ---
        non_lus = sum(1 for m in tous if not m.lu)
        context.update({
            "total_messages": len(tous),
            "nb_nouveaux": non_lus,
            "nb_lus": len(tous) - non_lus,
            "messages_non_lus": non_lus,
        })

        # --- Filtres ---
        q = get.get("q", "").strip().lower()
        statut = get.get("statut", "")
        restaurant = get.get("restaurant", "")
        du = parse_date(get.get("du", "") or "")
        au = parse_date(get.get("au", "") or "")

        def correspond(m):
            if statut == "nouveau" and m.lu:
                return False
            if statut == "lu" and not m.lu:
                return False
            if restaurant and (m.restaurant or "") != restaurant:
                return False
            jour = timezone.localtime(m.date_envoi).date()
            if du and jour < du:
                return False
            if au and jour > au:
                return False
            if q and q not in f"{m.nom} {m.email} {m.restaurant or ''}".lower():
                return False
            return True

        page_obj = Paginator([m for m in tous if correspond(m)], self.par_page).get_page(get.get("page"))
        params = get.copy()
        params.pop("page", None)

        context.update({
            "page_obj": page_obj,
            "messages_recus": page_obj.object_list,
            "qs": params.urlencode(),
            "restaurants_choices": sorted({m.restaurant for m in tous if m.restaurant}),
            "filtre_q": get.get("q", ""),
            "filtre_statut": statut,
            "filtre_restaurant": restaurant,
            "filtre_du": get.get("du", ""),
            "filtre_au": get.get("au", ""),
        })
        return context


class MessagesMarquerLusView(SuperAdminRequiredMixin, View):
    """Marque comme lus les messages cochés dans la liste."""

    def post(self, request):
        ids = [i for i in request.POST.getlist("ids") if i.isdigit()]
        nombre = MessageContact.objects.filter(pk__in=ids, lu=False).update(lu=True)
        if nombre:
            messages.success(request, f"{nombre} message{'s' if nombre > 1 else ''} marqué{'s' if nombre > 1 else ''} comme lu{'s' if nombre > 1 else ''}.")
        suivant = request.POST.get("next", "")
        if suivant and url_has_allowed_host_and_scheme(suivant, allowed_hosts={request.get_host()}):
            return redirect(suivant)
        return redirect("front_super_admin:tableau_de_bord")



class DetailMessageContactView(SuperAdminRequiredMixin, View):
    def get(self, request, pk):
        message_recu = get_object_or_404(MessageContact, pk=pk)
        if not message_recu.lu:
            message_recu.lu = True
            message_recu.save(update_fields=["lu"])
        return render(request, "front_super_admin/detail_message_contact.html", {"message": message_recu})
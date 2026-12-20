# Create your front-admin views here.

import os
import calendar
import logging
from datetime import timedelta
from django.contrib import messages
from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm, PasswordResetForm
from django.contrib.auth.views import LoginView
from django.db.models import F, Q, Sum, Count, Exists, OuterRef
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.views import View
from django.views.generic import CreateView, ListView, TemplateView, UpdateView, DeleteView, DetailView
from backend.forms import (
    CategorieForm, ProduitForm, RestaurantForm, RestaurantPhotoForm, RestaurantTableCountForm,ProduitPhotoForm,ProfilForm, LogoForm,
    FedaPayConfigForm,PhotoProfilForm,
)
from backend.models import (
    Categorie,
    Commande,
    LigneCommande,
    Paiement,
    Produit,
    Restaurant,
    RestaurantPhoto,
    RestaurantTable,
    RestaurantUtilisateur,
    ProduitHistorique,
    ProduitPhoto,
    Abonnement,
)
from django.db import transaction  
from .forms import ConnexionAdminForm, InscriptionAdminForm
from .mixins import RestaurantActifRequiredMixin, ErreursFormulaireMixin
from .utils import generer_pdf_qr_codes, generer_qr_code
from django.core.paginator import Paginator
from django.conf import settings
from django.core.mail import send_mail
from django.core.files.base import ContentFile
from django.db.models.functions import TruncDate
from django.urls import reverse
from backend.signals import get_commande_pour_ticket
from backend import fedapay_client
from backend.fedapay_client import FedaPayError
from openpyxl import Workbook
from openpyxl.styles import Font, Alignment, PatternFill
from openpyxl.utils import get_column_letter
from backend.abonnements import PRIX_ABONNEMENT, activer_abonnement_depuis_paiement
from backend.models import DUREE_ESSAI_JOURS
from django.http import JsonResponse
from django.contrib.auth.views import PasswordResetView, PasswordResetDoneView
from django.contrib.auth.views import PasswordResetConfirmView, PasswordResetCompleteView
from django.utils.translation import gettext as _

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Authentification
# ---------------------------------------------------------------------------


class InscriptionAdminView(CreateView):
    """
    Inscription d'un nouvel administrateur + restaurant. Le compte est créé
    mais le restaurant reste inactif tant que le Super Administrateur ne l'a
    pas validé (section 3.2) : l'admin est redirigé vers la page d'attente.
    """
    form_class = InscriptionAdminForm
    template_name = "front_admin/inscription.html"

    def form_valid(self, form):
        self.object = form.save()

        # Récupération des données nettoyées du formulaire
        data = form.cleaned_data

        # Envoi de l'e-mail de notification
        subject = f"Nouvelle inscription du restaurant {data.get('nom_restaurant') or 'Non renseigné'}"
        body = (
            f"Nom d'utilisateur : {self.object.username}\n"
            f"Restaurant : {data.get('nom_restaurant') or 'Non renseigné'}\n"
            f"E-mail : {data.get('email', self.object.email)}\n\n"
        )
        try:
            send_mail(
                subject=subject,
                message=body,
                from_email=getattr(settings, "EMAIL_HOST_USER", None),
                recipient_list=[getattr(settings, "CONTACT_EMAIL", "germainetchalla@gmail.com")],
                fail_silently=True,
            )
        except Exception:
            pass  # l'inscription ne doit jamais échouer à cause d'un souci d'e-mail

         # Connexion automatique après inscription
        login(self.request, self.object)

        # On réaffiche la page d'inscription avec un formulaire vierge
        # + un flag pour déclencher la modale d'attente d'activation
        return render(self.request, self.template_name, {
            "form": self.form_class(),
            "show_activation_modal": True,
        })


class ConnexionAdminView(LoginView):
    """Connexion standard par session Django (cf. section 4 : Auth Django par session)."""
    template_name = "front_admin/connexion.html"
    authentication_form = ConnexionAdminForm

    def get_success_url(self):
        return reverse_lazy("front_admin:tableau_de_bord")


@login_required
def deconnexion(request):
    logout(request)
    return render(request, "front_admin/deconnexion.html")


@login_required
def en_attente_activation(request):
    """Page affichée à un admin dont le restaurant n'est pas encore activé."""
    association = (
        RestaurantUtilisateur.objects.filter(utilisateur=request.user)
        .select_related("restaurant")
        .first()
    )
    if association and association.restaurant.actif:
        return redirect("front_admin:tableau_de_bord")
    return render(request, "front_admin/en_attente_activation.html", {"association": association})


# ---------------------------------------------------------------------------
# Tableau de bord (commandes en temps réel, via l'API DRF du backend)
# ---------------------------------------------------------------------------

class TableauDeBordView(RestaurantActifRequiredMixin, TemplateView):
    """
    Tableau de bord : les colonnes "en attente / en préparation / servies"
    restent en temps réel (JS + polling sur l'API backend, cf. commentaire
    dans le template). Les cartes de synthèse, le graphique d'évolution, le
    top produits, l'abonnement et les commandes récentes sont calculés ici,
    côté serveur, à partir des vraies commandes du restaurant connecté.
    """
    template_name = "front_admin/tableau_de_bord.html"
    JOURS_COURTS = ["Lun", "Mar", "Mer", "Jeu", "Ven", "Sam", "Dim"]

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        maintenant = timezone.now()
        debut_jour = maintenant.replace(hour=0, minute=0, second=0, microsecond=0)
        debut_hier = debut_jour - timedelta(days=1)
        debut_semaine = debut_jour - timedelta(days=debut_jour.weekday())

        commandes = Commande.objects.visibles_restaurant().filter(restaurant=self.restaurant).exclude(statut=Commande.Statut.ANNULEE)
        commandes_jour_qs = commandes.filter(date_commande__gte=debut_jour)
        commandes_hier_qs = commandes.filter(date_commande__gte=debut_hier, date_commande__lt=debut_jour)

        def variation(aujourd_hui, hier):
            if not hier:
                return None
            return round((aujourd_hui - hier) / hier * 100)

        commandes_jour = commandes_jour_qs.count()
        commandes_hier = commandes_hier_qs.count()
        lignes_jour = LigneCommande.objects.filter(commande__in=commandes_jour_qs)
        lignes_hier = LigneCommande.objects.filter(commande__in=commandes_hier_qs)
        ca_jour = lignes_jour.aggregate(total=Sum(F("quantite") * F("prix_unitaire")))["total"] or 0
        ca_hier = lignes_hier.aggregate(total=Sum(F("quantite") * F("prix_unitaire")))["total"] or 0

        en_attente_qs = commandes.filter(statut=Commande.Statut.EN_ATTENTE)
        en_preparation_qs = commandes.filter(statut=Commande.Statut.EN_PREPARATION)
        seuil_attente = maintenant - timedelta(minutes=10)

        context.update({
            "commandes_jour": commandes_jour,
            "variation_commandes": variation(commandes_jour, commandes_hier),
            "en_attente": en_attente_qs.count(),
            "en_attente_longue": en_attente_qs.filter(date_commande__lte=seuil_attente).count(),
            "en_preparation": en_preparation_qs.count(),
            "servies_jour": commandes_jour_qs.filter(statut=Commande.Statut.SERVIE).count(),
            "ca_jour": ca_jour,
            "variation_ca": variation(ca_jour, ca_hier),
        })
        # Total catégories / produits du restaurant (indépendant des commandes du jour)
        categories_qs = Categorie.objects.filter(restaurant=self.restaurant)
        produits_qs = Produit.objects.filter(restaurant=self.restaurant)
        context["total_categories"] = categories_qs.count()
        context["total_produits"] = produits_qs.count()
        context["produits_indisponibles"] = produits_qs.filter(disponible=False).count()

        # Évolution des commandes : toutes les périodes du menu déroulant
        aujourd_hui = timezone.localdate()
        lundi = aujourd_hui - timedelta(days=aujourd_hui.weekday())
        premier_mois = aujourd_hui.replace(day=1)
        premier_mois_passe = (premier_mois - timedelta(days=1)).replace(day=1)
        nb_jours_mois = calendar.monthrange(premier_mois.year, premier_mois.month)[1]
        nb_jours_mois_passe = calendar.monthrange(premier_mois_passe.year, premier_mois_passe.month)[1]

        context["evolution_data"] = {
            "semaine": self._serie_evolution(commandes, lundi, 7, True),
            "semaine_passee": self._serie_evolution(commandes, lundi - timedelta(days=7), 7, True),
            "mois": self._serie_evolution(commandes, premier_mois, nb_jours_mois, False),
            "mois_passe": self._serie_evolution(commandes, premier_mois_passe, nb_jours_mois_passe, False),
        }

        # Top 5 des produits les plus vendus (toutes commandes du restaurant)
        # TableauDeBordView : une seule base pour les lignes
        lignes_valides = LigneCommande.objects.filter(commande__in=commandes)  # `commandes` est déjà visible et non annulé
        top_produits_qs = (
            lignes_valides.values("produit__nom")
            .annotate(total_quantite=Sum("quantite"))
            .order_by("-total_quantite")[:5]
        )
        total_toutes_lignes = lignes_valides.aggregate(total=Sum("quantite"))["total"] or 0
                
        top_produits = list(top_produits_qs)
        total_quantite_globale = sum(p["total_quantite"] for p in top_produits) or 0
        total_toutes_lignes = (
            LigneCommande.objects.filter(commande__restaurant=self.restaurant)
            .aggregate(total=Sum("quantite"))["total"] or 0
        )
        total_toutes_lignes = lignes_valides.aggregate(total=Sum("quantite"))["total"] or 0
        autres = max(total_toutes_lignes - total_quantite_globale, 0)
        base_pourcentage = total_toutes_lignes or 1
        for produit in top_produits:
            produit["pourcentage"] = round(produit["total_quantite"] / base_pourcentage * 100)
        context["top_produits"] = top_produits
        context["autres_pourcentage"] = round(autres / base_pourcentage * 100) if total_toutes_lignes else 0

        # Abonnement (statut, jours restants, progression)
        abonnement = getattr(self.restaurant, "abonnement", None)
        if abonnement:
            duree_totale = abonnement.duree_totale_jours()
            jours_restants = max((abonnement.date_expiration - maintenant).days, 0)
            jours_ecoules = max(duree_totale - jours_restants, 0)
            context["abonnement"] = abonnement
            context["abonnement_jours_restants"] = jours_restants
            context["abonnement_progression"] = min(round(jours_ecoules / duree_totale * 100), 100)

        # Commandes récentes (les 5 dernières, tous statuts), avec le montant
        # total annoté directement en base (somme quantité x prix_unitaire)
        
        context["commandes_recentes"] = (
            commandes.select_related("table")
            .prefetch_related("lignes__produit")
            .order_by("-date_commande")[:5]
        )
        return context

    
    def _serie_evolution(self, commandes, debut, nb_jours, label_semaine):
        """Nombre de commandes par jour à partir de `debut` (date) sur `nb_jours` jours."""
        aujourd_hui = timezone.localdate()
        fin = debut + timedelta(days=nb_jours)
        compteurs = {
            ligne["jour"]: ligne["n"]
            for ligne in (
                commandes.filter(date_commande__date__gte=debut, date_commande__date__lt=fin)
                .annotate(jour=TruncDate("date_commande"))
                .values("jour")
                .annotate(n=Count("id"))
                .order_by()
            )
        }
        labels, valeurs = [], []
        for i in range(nb_jours):
            jour = debut + timedelta(days=i)
            labels.append(self.JOURS_COURTS[jour.weekday()] if label_semaine else str(jour.day))
            # None = pas de point pour les jours à venir
            valeurs.append(None if jour > aujourd_hui else compteurs.get(jour, 0))
        return {"labels": labels, "valeurs": valeurs}    


class CommandeHistoriqueView(RestaurantActifRequiredMixin, ListView):
    """
    Vue d'ensemble des commandes : statistiques, filtres (statut, table,
    recherche) et liste. Pour le changement de statut en un clic sans
    rechargement, voir le tableau de bord (API temps réel).
    """
    template_name = "front_admin/commande.html"
    context_object_name = "commandes"
    paginate_by = 20

    def get_queryset(self):
        queryset = (
            Commande.objects.visibles_restaurant().filter(restaurant=self.restaurant)
            .select_related("table", "paiement")
            .prefetch_related("lignes__produit")
            .order_by("-date_commande")
        )
        statut = self.request.GET.get("statut")
        if statut:
            queryset = queryset.filter(statut=statut)
        table_id = self.request.GET.get("table")
        if table_id:
            queryset = queryset.filter(table_id=table_id)
        recherche = self.request.GET.get("q", "").strip()
        if recherche:
            queryset = queryset.filter(
                Q(numero_commande__icontains=recherche)
                | Q(table__numero__icontains=recherche)
                | Q(email_client__icontains=recherche)
                | Q(telephone_client__icontains=recherche)
            )
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        toutes = Commande.objects.visibles_restaurant().filter(restaurant=self.restaurant)
        context["statuts"] = Commande.Statut.choices
        context["statut_actif"] = self.request.GET.get("statut", "")
        context["table_active"] = self.request.GET.get("table", "")
        context["recherche"] = self.request.GET.get("q", "")
        context["tables"] = self.restaurant.tables.order_by("numero")
        context["total_commandes"] = toutes.count()
        context["nombre_en_attente"] = toutes.filter(statut=Commande.Statut.EN_ATTENTE).count()
        context["nombre_en_preparation"] = toutes.filter(statut=Commande.Statut.EN_PREPARATION).count()
        context["nombre_servies"] = toutes.filter(statut=Commande.Statut.SERVIE).count()
        context["nombre_payees"] = toutes.filter(paiement__statut=Paiement.Statut.REUSSI).count()
        params = self.request.GET.copy()
        params.pop("page", None)
        context["querystring"] = params.urlencode()
        return context


class CommandeDetailView(RestaurantActifRequiredMixin, DetailView):
    """Fiche détail d'une commande : produits, montant, et actions (statut, encaissement)."""
    template_name = "front_admin/detail_commande.html"
    context_object_name = "commande"

    def get_queryset(self):
        return (
            Commande.objects.filter(restaurant=self.restaurant)
            .select_related("table", "paiement", "restaurant")
            .prefetch_related("lignes__produit")
        )

class CommandeChangerStatutView(RestaurantActifRequiredMixin, View):
    """Fait avancer le statut d'une commande d'une étape (en attente -> en préparation -> servie)."""

    PROCHAIN_STATUT = {
        Commande.Statut.EN_ATTENTE: Commande.Statut.EN_PREPARATION,
        Commande.Statut.EN_PREPARATION: Commande.Statut.SERVIE,
    }

    def post(self, request, pk):
        commande = get_object_or_404(Commande, pk=pk, restaurant=self.restaurant)
        prochain = self.PROCHAIN_STATUT.get(commande.statut)
        if prochain:
            commande.statut = prochain
            commande.save(update_fields=["statut"])
            messages.success(request, 
            _("Commande %(numero)s : statut mis à jour.") % {"numero": commande.numero_commande},
            )
        
        return redirect("front_admin:commande_detail", pk=commande.pk)


class CommandeEncaisserView(RestaurantActifRequiredMixin, View):
    """
    Enregistre le paiement d'une commande "paiement à table" : crée (ou met à
    jour) le Paiement associé avec le statut REUSSI. Pour le mobile money, la
    confirmation passe par le webhook de l'agrégateur (PaiementWebhookAPIView),
    pas par cette action manuelle.
    """

    def post(self, request, pk):
        commande = get_object_or_404(Commande, pk=pk, restaurant=self.restaurant)

        if commande.statut == Commande.Statut.ANNULEE:
            messages.error(request, _("Impossible d'encaisser une commande annulée."))
            return redirect("front_admin:commande_detail", pk=commande.pk)

        if commande.mode_paiement != Commande.ModePaiement.TABLE:
            messages.error(request, _("Seules les commandes en paiement à table s'encaissent manuellement ici."))
            return redirect("front_admin:commande_detail", pk=commande.pk)

        Paiement.objects.update_or_create(
            commande=commande,
            defaults={
                "reference": f"TABLE-{commande.numero_commande}",
                "montant": commande.montant_total,
                "statut": Paiement.Statut.REUSSI,
            },
        )
        messages.success(request, 
        _("Commande %(numero)s encaissée.") % {"numero": commande.numero_commande},
        )
        return redirect("front_admin:commande_detail", pk=commande.pk)

class CommandeAnnulerView(RestaurantActifRequiredMixin, View):
    """Annule une commande (uniquement en attente ou en préparation, et non payée)."""

    def post(self, request, pk):
        commande = get_object_or_404(Commande, pk=pk, restaurant=self.restaurant)

        if commande.statut == Commande.Statut.ANNULEE:
            messages.info(request, 
            _("Commande %(numero)s : déjà annulée.") % {"numero": commande.numero_commande},)
        elif commande.statut == Commande.Statut.SERVIE:
            messages.error(request, _("Une commande déjà servie ne peut plus être annulée."))
        elif commande.est_payee:
            messages.warning(
                request,
                _("Cette commande est déjà payée : elle ne peut pas être annulée "
                "sans remboursement."),
            )
        else:
            commande.statut = Commande.Statut.ANNULEE
            commande.save(update_fields=["statut"])
            messages.success(request, 
             _("Commande %(numero)s annulée.") % {"numero": commande.numero_commande},
            )
        
        return redirect("front_admin:commande_detail", pk=commande.pk)
# ---------------------------------------------------------------------------
# Menu : catégories
# ---------------------------------------------------------------------------

class CategorieListView(RestaurantActifRequiredMixin, ListView):
    template_name = "front_admin/categorie.html"
    context_object_name = "categories"
    paginate_by = 25

    def get_queryset(self):
        qs = Categorie.objects.filter(restaurant=self.restaurant).order_by("ordre")
        q = self.request.GET.get("q")
        if q:
            qs = qs.filter(nom__icontains=q)
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        base_qs = Categorie.objects.filter(restaurant=self.restaurant)
        context["total_categories"] = base_qs.count()
        context["categories_actives"] = base_qs.filter(active=True).count()
        context["categories_inactives"] = base_qs.filter(active=False).count()
        context.setdefault("form", CategorieForm(restaurant=self.restaurant))  # ← ligne ajoutée
        return context

    

class CategorieCreateView(RestaurantActifRequiredMixin, CreateView):
    form_class = CategorieForm
    http_method_names = ["post"]  # créée uniquement via la modale d'ajout
    success_url = reverse_lazy("front_admin:categories")

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["restaurant"] = self.restaurant
        return kwargs

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, _("Catégorie ajoutée avec succès."))
        return response

    def form_invalid(self, form):
        for field, errors in form.errors.items():
            for error in errors:
                prefix = "" if field == "__all__" else f"{form.fields[field].label} : "
                messages.error(self.request, f"{prefix}{error}")
        return redirect("front_admin:categories")


class CategorieUpdateView(RestaurantActifRequiredMixin, UpdateView):
    form_class = CategorieForm
    http_method_names = ["post"]  # modifiée uniquement via la modale d'édition
    success_url = reverse_lazy("front_admin:categories")

    def get_queryset(self):
        return Categorie.objects.filter(restaurant=self.restaurant)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["restaurant"] = self.restaurant
        return kwargs

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, _("Catégorie modifiée avec succès."))
        return response

    def form_invalid(self, form):
        for field, errors in form.errors.items():
            for error in errors:
                prefix = "" if field == "__all__" else f"{form.fields[field].label} : "
                messages.error(self.request, f"{prefix}{error}")
        return redirect("front_admin:categories")


class CategorieDeleteView(RestaurantActifRequiredMixin, DeleteView):
    model = Categorie
    success_url = reverse_lazy("front_admin:categories")
    http_method_names = ["post"]

    def get_queryset(self):
        return Categorie.objects.filter(restaurant=self.restaurant)

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, _("Catégorie supprimée avec succès."))
        return response 




# ---------------------------------------------------------------------------
# Menu : produits
# ---------------------------------------------------------------------------


class ProduitListView(RestaurantActifRequiredMixin, ListView):
    template_name = "front_admin/produit.html"
    context_object_name = "produits"
    paginate_by = 25

    # Une couleur de pastille par catégorie (répartie selon l'id de la catégorie)
    COULEURS_CATEGORIES = ["orange", "blue", "red", "green", "purple"]

    def get_queryset(self):
        qs = (
            Produit.objects.filter(restaurant=self.restaurant)
            .select_related("categorie")
            .order_by("ordre")
        )
        q = self.request.GET.get("q", "").strip()
        if q:
            qs = qs.filter(nom__icontains=q)

        categorie = self.request.GET.get("categorie", "")
        if categorie.isdigit():
            qs = qs.filter(categorie_id=categorie)

        statut = self.request.GET.get("statut", "")
        if statut == "disponible":
            qs = qs.filter(disponible=True)
        elif statut == "indisponible":
            qs = qs.filter(disponible=False)
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        # Cartes de synthèse : calculées sur TOUS les produits du restaurant
        # (pas sur la page ni sur le filtre en cours)
        base_qs = Produit.objects.filter(restaurant=self.restaurant)
        aujourd_hui = timezone.localdate()
        context["total_produits"] = base_qs.count()
        context["produits_disponibles"] = base_qs.filter(disponible=True).count()
        context["produits_indisponibles"] = base_qs.filter(disponible=False).count()
        context["promotions_actives"] = base_qs.filter(
            prix_promo__isnull=False,
            promo_debut__lte=aujourd_hui,
            promo_fin__gte=aujourd_hui,
        ).count()

        # Liste des catégories (filtre + select des modales)
        context["categories"] = Categorie.objects.filter(restaurant=self.restaurant).order_by("ordre")

        # Couleur de la pastille "catégorie" pour chaque ligne
        produits = list(context["produits"])
        for produit in produits:
            produit.couleur = self.COULEURS_CATEGORIES[produit.categorie_id % len(self.COULEURS_CATEGORIES)]
        context["produits"] = produits

        # Valeurs actives des filtres + querystring pour la pagination
        context["categorie_active"] = self.request.GET.get("categorie", "")
        context["statut_actif"] = self.request.GET.get("statut", "")
        context["recherche"] = self.request.GET.get("q", "")
        params = self.request.GET.copy()
        params.pop("page", None)
        context["querystring"] = params.urlencode()
        return context


class ProduitCreateView(ErreursFormulaireMixin, RestaurantActifRequiredMixin, CreateView):
    form_class = ProduitForm
    http_method_names = ["post"]  # créé uniquement via la modale d'ajout
    success_url = reverse_lazy("front_admin:produits")

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["restaurant"] = self.restaurant
        return kwargs

    def post(self, request, *args, **kwargs):
        if not Categorie.objects.filter(restaurant=self.restaurant).exists():
            messages.error(request, _("Créez d'abord une catégorie avant d'ajouter un produit."))
            return redirect("front_admin:categories")
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        form.instance.restaurant = self.restaurant
        response = super().form_valid(form)
        ProduitHistorique.objects.create(
            produit=self.object,
            cle="cree",
            type_evenement=ProduitHistorique.TypeEvenement.CREATION,
        )
        messages.success(self.request, _("Produit ajouté avec succès."))
        return response



class ProduitUpdateView(ErreursFormulaireMixin, RestaurantActifRequiredMixin, UpdateView):
    form_class = ProduitForm
    http_method_names = ["post"]  # modifié uniquement via une modale de modification
 
    def get_queryset(self):
        return Produit.objects.filter(restaurant=self.restaurant)
 
    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["restaurant"] = self.restaurant
        return kwargs
 
    def get_success_url(self):
        return self.url_retour()
 
    def form_valid(self, form):
        ancien = self.get_queryset().filter(pk=self.object.pk).first()
        response = super().form_valid(form)
        if ancien:
            T = ProduitHistorique.TypeEvenement
            evenements = []
            if ancien.prix_promo != self.object.prix_promo:
                if self.object.prix_promo:
                    evenements.append(("promo_maj", {"prix": int(self.object.prix_promo)}, T.PRIX))
                else:
                    evenements.append(("promo_retire", {}, T.PRIX))
            elif ancien.prix != self.object.prix:
                evenements.append(("prix_maj", {"prix": int(self.object.prix)}, T.PRIX))

            if ancien.disponible != self.object.disponible:
                evenements.append(("statut", {"disponible": self.object.disponible}, T.STATUT))

            autres_champs_changes = (
                ancien.nom != self.object.nom
                or ancien.description != self.object.description
                or ancien.ingredients != self.object.ingredients
                or ancien.categorie_id != self.object.categorie_id
                or ancien.ordre != self.object.ordre
            )
            if autres_champs_changes and not evenements:
                evenements.append(("infos", {}, T.AUTRE))

            for cle, params, type_evenement in evenements:
                ProduitHistorique.objects.create(
                    produit=self.object, cle=cle, params=params, type_evenement=type_evenement
                )
                
        messages.success(self.request, _("Produit modifié avec succès."))
        return response


class ProduitDeleteView(RestaurantActifRequiredMixin, DeleteView):
    model = Produit
    success_url = reverse_lazy("front_admin:produits")
    http_method_names = ["post"]

    def get_queryset(self):
        return Produit.objects.filter(restaurant=self.restaurant)

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, _("Produit supprimé avec succès."))
        return response
    



def _en_date(valeur):
    """Accepte un DateField ou un DateTimeField et renvoie toujours une date."""
    return valeur.date() if hasattr(valeur, "date") else valeur
 
 
class ProduitDetailView(RestaurantActifRequiredMixin, DetailView):
    """Fiche détail d'un produit (page à part)."""
    template_name = "front_admin/produit_detail.html"
    context_object_name = "produit"
 
    def get_queryset(self):
        # 404 si le produit n'appartient pas au restaurant connecté
        return (
            Produit.objects.filter(restaurant=self.restaurant)
            .select_related("categorie")
            .prefetch_related("galerie", "historique")
        )


    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        produit = self.object
 
        couleurs = ProduitListView.COULEURS_CATEGORIES
        context["couleur"] = couleurs[produit.categorie_id % len(couleurs)]
        context["categories"] = Categorie.objects.filter(restaurant=self.restaurant).order_by("ordre")
 
        # Promotion : réduction et état (à venir / en cours / terminée)
        context["reduction"] = None
        context["reduction_pourcentage"] = None
        context["statut_promo"] = None
        if produit.prix_promo:
            reduction = produit.prix - produit.prix_promo
            context["reduction"] = reduction
            context["reduction_pourcentage"] = round(reduction / produit.prix * 100) if produit.prix else 0
 
            debut = _en_date(produit.promo_debut)
            fin = _en_date(produit.promo_fin)
            if debut and fin:
                aujourd_hui = timezone.localdate()
                if aujourd_hui < debut:
                    context["statut_promo"] = "a_venir"
                elif aujourd_hui > fin:
                    context["statut_promo"] = "terminee"
                else:
                    context["statut_promo"] = "en_cours"
        return context
 
 
class ProduitBasculerDisponibiliteView(RestaurantActifRequiredMixin, View):
    """Bouton "Disponible / Indisponible" de la fiche produit."""
 
    def post(self, request, pk):
        produit = get_object_or_404(Produit, pk=pk, restaurant=self.restaurant)
        produit.disponible = not produit.disponible
        produit.save(update_fields=["disponible"])
        etat = "disponible" if produit.disponible else "indisponible"
        ProduitHistorique.objects.create(
            produit=produit,
            cle="statut",
            params={"disponible": produit.disponible},
            type_evenement=ProduitHistorique.TypeEvenement.STATUT,
        )
        if produit.disponible:
            messages.success(request, _("« %(nom)s » est maintenant disponible.") % {"nom": produit.nom})
        else:
            messages.success(request, _("« %(nom)s » est maintenant indisponible.") % {"nom": produit.nom})
        
        return redirect("front_admin:produit_detail", pk=produit.pk)


class ProduitPhotoAjouterView(RestaurantActifRequiredMixin, View):
    def post(self, request, pk):
        produit = get_object_or_404(Produit, pk=pk, restaurant=self.restaurant)
        form = ProduitPhotoForm(request.POST, request.FILES)
        if form.is_valid():
            photo = form.save(commit=False)
            photo.produit = produit
            photo.ordre = produit.galerie.count()
            photo.save()
            messages.success(request, _("Photo ajoutée à la galerie."))
        else:
            messages.error(request, _("Impossible d'ajouter cette image."))
        return redirect("front_admin:produit_detail", pk=produit.pk)


class ProduitPhotoSupprimerView(RestaurantActifRequiredMixin, View):
    def post(self, request, pk):
        photo = get_object_or_404(ProduitPhoto, pk=pk, produit__restaurant=self.restaurant)
        produit_pk = photo.produit_id
        photo.delete()
        messages.success(request, _("Photo supprimée."))
        return redirect("front_admin:produit_detail", pk=produit_pk)



class ProduitPhotoDefinirPrincipaleView(RestaurantActifRequiredMixin, View):
    """
    Échange l'image principale du produit avec une photo de la galerie.
    Aucune nouvelle ligne créée => pas de duplication.
    """

    def post(self, request, pk):
        photo = get_object_or_404(ProduitPhoto, pk=pk, produit__restaurant=self.restaurant)
        produit = photo.produit

        nouveau_nom = os.path.basename(photo.image.name)
        nouveau_contenu = ContentFile(photo.image.read())

        if produit.image:
            ancien_nom = os.path.basename(produit.image.name)
            ancien_contenu = ContentFile(produit.image.read())
            photo.image.save(ancien_nom, ancien_contenu, save=True)
        else:
            photo.delete()

        produit.image.save(nouveau_nom, nouveau_contenu, save=False)
        produit.save(update_fields=["image"])

        ProduitHistorique.objects.create(
            produit=produit,
            cle="image",
            type_evenement=ProduitHistorique.TypeEvenement.AUTRE,
        )
        messages.success(request, _("Image principale mise à jour."))
        return redirect("front_admin:produit_detail", pk=produit.pk)


# ---------------------------------------------------------------------------
# Restaurant, tables et QR codes
# ---------------------------------------------------------------------------
def synchroniser_tables(request, restaurant, nombre_souhaite):
    """Crée les tables manquantes (1..nombre_souhaite) avec leur QR code."""
    vraies_tables = restaurant.tables.exclude(numero=0)
    existantes = set(vraies_tables.values_list("numero", flat=True))
    a_creer = [n for n in range(1, nombre_souhaite + 1) if n not in existantes]

    for numero in a_creer:
        table = RestaurantTable.objects.create(restaurant=restaurant, numero=numero)
        generer_qr_code(table, request)

    if nombre_souhaite < vraies_tables.count():
        if a_creer:
            messages.success(request, 
             _("%(n)s table(s) ajoutée(s) avec leur QR code.") % {"n": len(a_creer)},
            )
       
        messages.warning(
            request,
            _("Pour réduire le nombre de tables, supprimez les tables existantes une à une "
            "(impossible si des commandes y sont déjà rattachées)."),
        )
    elif a_creer:
        messages.success(request, 
        _("%(n)s table(s) ajoutée(s) avec leur QR code.") % {"n": len(a_creer)},
        )
    
    else:
        messages.info(request, _("Le nombre de tables est déjà à jour."))


class RestaurantSettingsView(RestaurantActifRequiredMixin, TemplateView):
    """
    Une seule page pour les informations du restaurant ET la gestion des
    tables (section 3.2). Le champ caché "formulaire" distingue les deux
    soumissions possibles.
    """
    template_name = "front_admin/restaurant.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.setdefault("restaurant_form", RestaurantForm(instance=self.restaurant))
        # la table numéro 0 est une table "virtuelle" créée par ApercuMenuView
        # pour la prévisualisation admin : elle ne doit jamais apparaître ici.
        vraies_tables = self.restaurant.tables.exclude(numero=0)
        context.setdefault(
            "table_count_form",
            RestaurantTableCountForm(initial={"nombre_tables": vraies_tables.count()}),
        )
        context["tables"] = vraies_tables.order_by("numero")
        context.setdefault("photo_form", RestaurantPhotoForm())
        context["galerie"] = self.restaurant.galerie.all()
        # l'e-mail n'existe pas sur Restaurant : on l'affiche depuis le compte
        # utilisateur créé à l'inscription, sans toucher au modèle.
        context["admin_email"] = self.request.user.email
        
        # --- Données pour les aperçus Menu / Panier (carrousel « Aperçu côté client ») ---
        categories_apercu = list(
            Categorie.objects.filter(restaurant=self.restaurant, active=True).order_by("ordre")[:4]
        )
        produits_dispo = Produit.objects.filter(
            restaurant=self.restaurant, disponible=True
        ).order_by("ordre")

        context["apercu_categories"] = categories_apercu
        context["apercu_produits"] = (
            list(produits_dispo.filter(categorie=categories_apercu[0])[:3]) if categories_apercu else []
        )

        # Panier d'exemple : 2 premiers produits disponibles (quantités 1 et 2)
        panier = [
            {"produit": p, "quantite": q, "total": p.prix_actuel() * q}
            for p, q in zip(produits_dispo[:2], (1, 2))
        ]
        context["apercu_panier"] = panier
        context["apercu_total"] = sum(ligne["total"] for ligne in panier)
                
        return context

    def post(self, request, *args, **kwargs):
        if request.POST.get("formulaire") == "restaurant":
            form = RestaurantForm(request.POST, request.FILES, instance=self.restaurant)
            if form.is_valid():
                form.save()
                messages.success(request, _("Informations du restaurant mises à jour."))
                return redirect("front_admin:restaurant")
            return self.render_to_response(self.get_context_data(restaurant_form=form))


        if request.POST.get("formulaire") == "tables":
            form = RestaurantTableCountForm(request.POST)
            if form.is_valid():
                synchroniser_tables(request, self.restaurant, form.cleaned_data["nombre_tables"])
                return redirect("front_admin:restaurant")
            return self.render_to_response(self.get_context_data(table_count_form=form))
        


        if request.POST.get("formulaire") == "galerie":
            form = RestaurantPhotoForm(request.POST, request.FILES)
            if form.is_valid():
                photo = form.save(commit=False)
                photo.restaurant = self.restaurant
                # place la nouvelle photo après les existantes
                dernier_ordre = self.restaurant.galerie.count()
                photo.ordre = dernier_ordre
                photo.save()
                messages.success(request, _("Photo ajoutée à la galerie."))
                return redirect("front_admin:restaurant")
            return self.render_to_response(self.get_context_data(photo_form=form))

        return redirect("front_admin:restaurant")


class RestaurantPhotoDeleteView(RestaurantActifRequiredMixin, View):
    """Suppression d'une photo de la galerie (isolation stricte : filtrée par restaurant connecté)."""

    def post(self, request, pk):
        photo = get_object_or_404(RestaurantPhoto, pk=pk, restaurant=self.restaurant)
        photo.delete()
        messages.success(request, _("Photo supprimée."))
        return redirect("front_admin:restaurant")


class RestaurantPhotoDefinirPrincipaleView(RestaurantActifRequiredMixin, View):
    """
    Place la photo choisie en première position de la galerie : c'est elle
    qui sert d'image principale dans l'aperçu du menu (bandeau).
    """

    def post(self, request, pk):
        photo = get_object_or_404(RestaurantPhoto, pk=pk, restaurant=self.restaurant)

        autres = list(
            self.restaurant.galerie.exclude(pk=photo.pk).order_by("ordre", "id")
        )
        with transaction.atomic():
            for i, p in enumerate([photo] + autres):
                if p.ordre != i:
                    p.ordre = i
                    p.save(update_fields=["ordre"])

        messages.success(request, _("Image principale mise à jour."))
        return redirect("front_admin:restaurant")




class TablesQrPdfView(RestaurantActifRequiredMixin, View):
    """Téléchargement du PDF imprimable regroupant tous les QR codes de table."""

    def get(self, request, *args, **kwargs):
        tables = self.restaurant.tables.exclude(numero=0).order_by("numero")
        buffer = generer_pdf_qr_codes(self.restaurant, tables)
        response = HttpResponse(buffer, content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="qr-codes-{self.restaurant.slug}.pdf"'
        return response
        


class TableQrCodeView(RestaurantActifRequiredMixin, TemplateView):
    """Vue d'ensemble des tables du restaurant et de leurs QR codes."""
    template_name = "front_admin/table_qr_code.html"

    paginate_by = 25
    DELAI_REPAS = timedelta(hours=1)  # délai après le service avant que la table soit libre

    def _tables_avec_statut(self):
        """
        Tables du restaurant annotées avec `occupee` (True/False), calculé
        à partir des commandes.
        """
        S = Commande.Statut
        maintenant = timezone.now()

        commandes_actives = (
            Commande.objects.visibles_restaurant()   # à table, ou en ligne déjà payée
            .filter(table=OuterRef("pk"))
            .exclude(statut=S.ANNULEE)
            .filter(
                # en cours de traitement
                Q(statut__in=[S.EN_ATTENTE, S.EN_PREPARATION])
                # servie depuis moins du délai
                | Q(statut=S.SERVIE, date_service__gte=maintenant - self.DELAI_REPAS)
                # servie à table mais pas encore encaissée
                | (
                    Q(statut=S.SERVIE, mode_paiement=Commande.ModePaiement.TABLE)
                    & ~Q(paiement__statut=Paiement.Statut.REUSSI)
                )
            )
        )

        return (
            self.restaurant.tables.exclude(numero=0)
            .annotate(occupee=Exists(commandes_actives))
            .order_by("numero")
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        tables_qs = self._tables_avec_statut()

        # Les statistiques restent calculées sur TOUTES les tables
        total_tables = tables_qs.count()
        tables_libres = tables_qs.filter(occupee=False).count()
        qr_generes = tables_qs.exclude(qr_code="").count()
        qr_manquants = total_tables - qr_generes

        # Pagination : seules les tables de la page courante sont affichées
        paginator = Paginator(tables_qs, self.paginate_by)
        page_obj = paginator.get_page(self.request.GET.get("page"))

        tables = list(page_obj.object_list)
        for table in tables:
            table.lien_menu = self.request.build_absolute_uri(table.get_url_publique())
            table.statut_effectif = "OCCUPEE" if table.occupee else "LIBRE"
            table.statut_label = RestaurantTable.Statut(table.statut_effectif).label

        context["tables"] = tables
        context["page_obj"] = page_obj
        context["paginator"] = paginator
        context["page_range"] = paginator.get_elided_page_range(
            page_obj.number, on_each_side=1, on_ends=1
        )
        context["total_tables"] = total_tables
        context["tables_libres"] = tables_libres
        context["qr_generes"] = qr_generes
        context["qr_manquants"] = qr_manquants
        context.setdefault(
            "table_count_form",
            RestaurantTableCountForm(initial={"nombre_tables": total_tables}),
        )
        return context

    def post(self, request, *args, **kwargs):
        form = RestaurantTableCountForm(request.POST)
        if form.is_valid():
            synchroniser_tables(request, self.restaurant, form.cleaned_data["nombre_tables"])
            return redirect(request.path)
        # formulaire invalide : on réaffiche la page avec la modale rouverte
        return self.render_to_response(
            self.get_context_data(table_count_form=form, show_tables_modal=True)
        )



# ---------------------------------------------------------------------------
# Statistiques
# ---------------------------------------------------------------------------

PERIODES_STAT = {"7": 7, "30": 30, "90": 90, "365": 365}
LABELS_PERIODE_STAT = {"7": "7 jours", "30": "30 jours", "90": "90 jours", "365": "1 an"}


class StatistiqueView(RestaurantActifRequiredMixin, TemplateView):
    template_name = "front_admin/statistic.html"
    JOURS_COURTS = ["Lun", "Mar", "Mer", "Jeu", "Ven", "Sam", "Dim"]

    def _ca(self, debut, fin=None):
        # StatistiqueView._ca
        qs = LigneCommande.objects.filter(
            commande__in=Commande.objects.visibles_restaurant().filter(restaurant=self.restaurant),
            commande__date_commande__gte=debut,
        ).exclude(commande__statut=Commande.Statut.ANNULEE)
        if fin:
            qs = qs.filter(commande__date_commande__lt=fin)
        return qs.aggregate(total=Sum(F("quantite") * F("prix_unitaire")))["total"] or 0

    @staticmethod
    def _variation(actuel, precedent):
        if not precedent:
            return None
        return round((actuel - precedent) / precedent * 100)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        maintenant = timezone.now()
        aujourd_hui = timezone.localdate()
        debut_jour = maintenant.replace(hour=0, minute=0, second=0, microsecond=0)
        debut_hier = debut_jour - timedelta(days=1)
        debut_semaine = debut_jour - timedelta(days=debut_jour.weekday())
        debut_semaine_derniere = debut_semaine - timedelta(days=7)
        debut_mois = debut_jour.replace(day=1)
        debut_mois_passe = (debut_mois - timedelta(days=1)).replace(day=1)

        # --- Sélecteur de période ---
        periode = self.request.GET.get("periode", "30")
        if periode not in PERIODES_STAT:
            periode = "30"
        nb_jours = PERIODES_STAT[periode]
        debut_periode = debut_jour - timedelta(days=nb_jours - 1)
        debut_periode_prec = debut_periode - timedelta(days=nb_jours)

        context.update({
            "periode": periode,
            "periode_label": LABELS_PERIODE_STAT[periode],
            "date_debut_periode": debut_periode.date(),
            "date_fin_periode": aujourd_hui,
        })

        commandes = Commande.objects.visibles_restaurant().filter(restaurant=self.restaurant).exclude(statut=Commande.Statut.ANNULEE)
        cmd_periode_qs = commandes.filter(date_commande__gte=debut_periode)
        cmd_prec_qs = commandes.filter(date_commande__gte=debut_periode_prec, date_commande__lt=debut_periode)

        lignes_periode = LigneCommande.objects.filter(commande__in=cmd_periode_qs)
        lignes_prec = LigneCommande.objects.filter(commande__in=cmd_prec_qs)

        commandes_nb = cmd_periode_qs.count()
        commandes_nb_prec = cmd_prec_qs.count()
        ca_periode = lignes_periode.aggregate(total=Sum(F("quantite") * F("prix_unitaire")))["total"] or 0
        ca_prec = lignes_prec.aggregate(total=Sum(F("quantite") * F("prix_unitaire")))["total"] or 0
        panier_moyen = round(ca_periode / commandes_nb) if commandes_nb else 0
        panier_moyen_prec = round(ca_prec / commandes_nb_prec) if commandes_nb_prec else 0

        context.update({
            "commandes_nb": commandes_nb,
            "variation_commandes": self._variation(commandes_nb, commandes_nb_prec),
            "chiffre_affaires": ca_periode,
            "variation_ca": self._variation(ca_periode, ca_prec),
            "panier_moyen": panier_moyen,
            "variation_panier": self._variation(panier_moyen, panier_moyen_prec),
        })

        # --- Produit vedette ---
        context["produit_vedette"] = (
            lignes_periode.values("produit__nom")
            .annotate(total_quantite=Sum("quantite"))
            .order_by("-total_quantite")
            .first()
        )

        # --- Évolution commandes + CA (courbe combinée) ---
        evo_cmd = {
            e["jour"]: e["n"]
            for e in (
                cmd_periode_qs.annotate(jour=TruncDate("date_commande"))
                .values("jour").annotate(n=Count("id")).order_by()
            )
        }
        evo_ca = {
            e["jour"]: e["total"]
            for e in (
                lignes_periode.annotate(jour=TruncDate("commande__date_commande"))
                .values("jour").annotate(total=Sum(F("quantite") * F("prix_unitaire"))).order_by()
            )
        }
        labels, val_cmd, val_ca = [], [], []
        for i in range(nb_jours):
            jour = debut_periode.date() + timedelta(days=i)
            labels.append(jour.strftime("%d/%m"))
            val_cmd.append(evo_cmd.get(jour, 0))
            val_ca.append(float(evo_ca.get(jour, 0)))
        context.update({
            "evolution_labels": labels,
            "evolution_commandes": val_cmd,
            "evolution_ca": val_ca,
        })

        # --- Répartition par statut (donut) ---
        cmd_toutes_periode = Commande.objects.visibles_restaurant().filter(restaurant=self.restaurant, date_commande__gte=debut_periode)
        rep = {r["statut"]: r["n"] for r in cmd_toutes_periode.values("statut").annotate(n=Count("id"))}
        total_rep = sum(rep.values()) or 1
        definitions = [
            (Commande.Statut.EN_ATTENTE, "En attente"),
            (Commande.Statut.EN_PREPARATION, "En préparation"),
            (Commande.Statut.SERVIE, "Servie"),
            (Commande.Statut.ANNULEE, "Payée"),  # remplacé ci-dessous par un vrai statut payé
        ]
        payees_n = cmd_toutes_periode.filter(paiement__statut=Paiement.Statut.REUSSI).count()
        context["repartition_statuts"] = [
            {"key": "en_attente", "label": _("En attente"), "n": rep.get(Commande.Statut.EN_ATTENTE, 0),
             "pct": round(rep.get(Commande.Statut.EN_ATTENTE, 0) / total_rep * 100, 1)},
            {"key": "en_preparation", "label": _("En préparation"), "n": rep.get(Commande.Statut.EN_PREPARATION, 0),
             "pct": round(rep.get(Commande.Statut.EN_PREPARATION, 0) / total_rep * 100, 1)},
            {"key": "servie", "label": _("Servie"), "n": rep.get(Commande.Statut.SERVIE, 0),
             "pct": round(rep.get(Commande.Statut.SERVIE, 0) / total_rep * 100, 1)},
            {"key": "payee", "label": _("Payée"), "n": payees_n,
             "pct": round(payees_n / total_rep * 100, 1)},
        ]
        context["total_commandes_repartition"] = sum(rep.values())

        # --- Top 5 produits ---
        top_counts = (
            lignes_periode.values("produit_id")
            .annotate(total_quantite=Sum("quantite"))
            .order_by("-total_quantite")[:5]
        )
        produits_par_id = Produit.objects.in_bulk([t["produit_id"] for t in top_counts])
        context["top_produits"] = [
            {"produit": produits_par_id[t["produit_id"]], "total_quantite": t["total_quantite"]}
            for t in top_counts
            if t["produit_id"] in produits_par_id
        ]

        # --- Ventes par catégorie ---
        context["ventes_categorie"] = list(
            lignes_periode.values("produit__categorie__nom")
            .annotate(total=Sum(F("quantite") * F("prix_unitaire")))
            .order_by("-total")[:6]
        )

        # --- Commandes par jour (semaine en cours) ---
        fin_semaine = debut_semaine + timedelta(days=7)
        compteurs_semaine = {
            e["jour"]: e["n"]
            for e in (
                commandes.filter(date_commande__gte=debut_semaine, date_commande__lt=fin_semaine)
                .annotate(jour=TruncDate("date_commande")).values("jour").annotate(n=Count("id")).order_by()
            )
        }
        labels_sem, valeurs_sem = [], []
        for i in range(7):
            jour = debut_semaine.date() + timedelta(days=i)
            labels_sem.append(self.JOURS_COURTS[jour.weekday()])
            valeurs_sem.append(None if jour > aujourd_hui else compteurs_semaine.get(jour, 0))
        context["semaine_labels"] = labels_sem
        context["semaine_valeurs"] = valeurs_sem

        # --- Chiffre d'affaires par période ---
        ca_aujourd_hui = self._ca(debut_jour)
        ca_hier = self._ca(debut_hier, debut_jour)
        ca_semaine = self._ca(debut_semaine)
        ca_semaine_derniere = self._ca(debut_semaine_derniere, debut_semaine)
        ca_mois = self._ca(debut_mois)
        ca_mois_passe = self._ca(debut_mois_passe, debut_mois)

        context.update({
            "ca_aujourd_hui": ca_aujourd_hui,
            "variation_ca_jour": self._variation(ca_aujourd_hui, ca_hier),
            "ca_semaine": ca_semaine,
            "variation_ca_semaine": self._variation(ca_semaine, ca_semaine_derniere),
            "ca_mois": ca_mois,
            "ca_mois_passe": ca_mois_passe,
        })

        # --- Dernières commandes ---
        context["dernieres_commandes"] = (
            commandes.select_related("table")
            .prefetch_related("lignes__produit")
            .order_by("-date_commande")[:5]
        )

        # --- Abonnement ---
        abonnement = getattr(self.restaurant, "abonnement", None)
        context["abonnement"] = abonnement
        if abonnement:
            duree_totale = abonnement.duree_totale_jours()
            jours_restants = max((abonnement.date_expiration - maintenant).days, 0)
            jours_ecoules = max(duree_totale - jours_restants, 0)
            context["abonnement_jours_restants"] = jours_restants
            context["abonnement_progression"] = min(round(jours_ecoules / duree_totale * 100), 100)

        return context


class StatistiqueExportView(RestaurantActifRequiredMixin, View):
    """
    Export des statistiques au format Excel (.xlsx). Réutilise les mêmes
    calculs que StatistiqueView (période comprise) pour rester cohérent avec
    ce qui est affiché à l'écran. ?section=... permet de ne télécharger que
    les données d'un panneau précis (boutons de téléchargement individuels) ;
    sans ce paramètre, le classeur complet est généré (bouton « Exporter »).
    """

    def get(self, request, *args, **kwargs):
        stats_view = StatistiqueView()
        stats_view.request = request
        stats_view.restaurant = self.restaurant
        stats_view.kwargs = {}
        contexte = stats_view.get_context_data()

        section = request.GET.get("section", "")
        classeur = Workbook()
        classeur.remove(classeur.active)

        feuilles = {
            "evolution": self._feuille_evolution,
            "repartition": self._feuille_repartition,
            "categorie": self._feuille_categorie,
            "semaine": self._feuille_semaine,
            "top_produits": self._feuille_top_produits,
            "commandes": self._feuille_dernieres_commandes,
        }

        if section in feuilles:
            feuilles[section](classeur, contexte)
        else:
            self._feuille_kpis(classeur, contexte)
            for construire in feuilles.values():
                construire(classeur, contexte)

        nom_fichier = f"statistiques-{self.restaurant.slug}-{contexte['periode']}j"
        if section:
            nom_fichier += f"-{section}"
        nom_fichier += ".xlsx"

        response = HttpResponse(
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        response["Content-Disposition"] = f'attachment; filename="{nom_fichier}"'
        classeur.save(response)
        return response

    # -- feuilles ------------------------------------------------------

    @staticmethod
    def _entete(feuille, titres):
        feuille.append(titres)
        for cellule in feuille[1]:
            cellule.font = Font(bold=True, color="FFFFFF")
            cellule.fill = PatternFill("solid", fgColor="1B4B66")
            cellule.alignment = Alignment(horizontal="center")

    @staticmethod
    def _ajuster_largeurs(feuille):
        for colonne in feuille.columns:
            longueur = max((len(str(c.value)) for c in colonne if c.value is not None), default=8)
            feuille.column_dimensions[get_column_letter(colonne[0].column)].width = min(longueur + 3, 42)

    def _feuille_kpis(self, classeur, contexte):
        feuille = classeur.create_sheet(_("Résumé"))
        feuille.append([
            _("Statistiques — %(nom)s") % {"nom": self.restaurant.nom}])
        
        feuille.append([
            _("Période : %(debut)s au %(fin)s") % {
                "debut": contexte['date_debut_periode'].strftime("%d/%m/%Y"),
                "fin": contexte['date_fin_periode'].strftime("%d/%m/%Y"),
            }
        ])
        feuille.append([])
        self._entete(feuille, [_("Indicateur"), _("Valeur"), _("Variation (%)")])
        feuille.append([_("Nombre de commandes"), contexte["commandes_nb"], contexte["variation_commandes"]])
        feuille.append([_("Chiffre d'affaires (FCFA)"), float(contexte["chiffre_affaires"]), contexte["variation_ca"]])
        feuille.append([_("Panier moyen (FCFA)"), float(contexte["panier_moyen"]), contexte["variation_panier"]])
        vedette = contexte.get("produit_vedette")
        feuille.append([
            _("Produit le plus vendu"),
            vedette["produit__nom"] if vedette else "—",
            vedette["total_quantite"] if vedette else "",
        ])
        self._ajuster_largeurs(feuille)

    def _feuille_evolution(self, classeur, contexte):
        feuille = classeur.create_sheet(_("Évolution"))
        self._entete(feuille, [_("Date"), _("Commandes"), _("Chiffre d'affaires (FCFA)")])
        for date_label, nb, ca in zip(
            contexte["evolution_labels"], contexte["evolution_commandes"], contexte["evolution_ca"]
        ):
            feuille.append([date_label, nb, ca])
        self._ajuster_largeurs(feuille)

    def _feuille_repartition(self, classeur, contexte):
        feuille = classeur.create_sheet(_("Répartition par statut"))
        self._entete(feuille, [_("Statut"), _("Nombre de commandes"), _("Pourcentage")])
        for ligne in contexte["repartition_statuts"]:
            feuille.append([ligne["label"], ligne["n"], f"{ligne['pct']}%"])
        self._ajuster_largeurs(feuille)

    def _feuille_categorie(self, classeur, contexte):
        feuille = classeur.create_sheet(_("Ventes par catégorie"))
        self._entete(feuille, [_("Catégorie"), _("Chiffre d'affaires (FCFA)")])
        for ligne in contexte["ventes_categorie"]:
            feuille.append([ligne["produit__categorie__nom"] or _("Sans catégorie"), float(ligne["total"])])
        self._ajuster_largeurs(feuille)

    def _feuille_semaine(self, classeur, contexte):
        feuille = classeur.create_sheet(_("Commandes par jour"))
        self._entete(feuille, [_("Jour"), _("Nombre de commandes")])
        for jour, valeur in zip(contexte["semaine_labels"], contexte["semaine_valeurs"]):
            feuille.append([jour, valeur if valeur is not None else ""])
        self._ajuster_largeurs(feuille)

    def _feuille_top_produits(self, classeur, contexte):
        feuille = classeur.create_sheet(_("Top produits"))
        self._entete(feuille, [_("Rang"), _("Produit"), _("Quantité vendue")])
        for rang, ligne in enumerate(contexte["top_produits"], start=1):
            feuille.append([rang, ligne["produit"].nom, ligne["total_quantite"]])
        self._ajuster_largeurs(feuille)

    def _feuille_dernieres_commandes(self, classeur, contexte):
        feuille = classeur.create_sheet(_("Dernières commandes"))
        self._entete(feuille, [_("N° commande"), _("Table"), _("Client"), _("Montant (FCFA)"), _("Statut"), _("Date")])
        for commande in contexte["dernieres_commandes"]:
            feuille.append([
                commande.numero_commande,
                commande.table.numero if commande.table else "—",
                commande.email_client or commande.telephone_client or _("Client anonyme"),
                float(commande.montant_total),
                commande.get_statut_display(),
                timezone.localtime(commande.date_commande).strftime("%d/%m/%Y %H:%M"),
            ])
        self._ajuster_largeurs(feuille)


# ---------------------------------------------------------------------------
# Notifications (calculées à la volée - pas de modèle dédié pour l'instant)
# ---------------------------------------------------------------------------

class NotificationView(RestaurantActifRequiredMixin, TemplateView):
    """
    Pas de modèle Notification persistant à ce stade : les événements sont
    recalculés à chaque affichage à partir des commandes, paiements et de
    l'abonnement. Chaque notification porte une "categorie" (commande /
    paiement / abonnement) utilisée par le template pour les onglets, les
    badges et les icônes — il n'existe pas de catégorie "système" ici, la
    maquette en affichait une mais rien ne la nourrit côté données.
    """
    template_name = "front_admin/notification.html"

    PERIODES = {"7": 7, "30": 30, "90": 90}

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        maintenant = timezone.now()
        notifications = []

        commandes_attente = (
            Commande.objects.visibles_restaurant()
            .filter(restaurant=self.restaurant, statut=Commande.Statut.EN_ATTENTE)
            .select_related("table", "paiement").order_by("-date_commande")[:10]
        )
        for commande in commandes_attente:
            if commande.mode_paiement == Commande.ModePaiement.MOBILE_MONEY:
                date_notif = commande.paiement.date_paiement or commande.date_commande
                suffixe = "déjà payée"
            else:
                date_notif = commande.date_commande
                suffixe = "paiement à table"
            notifications.append({
                "type": "info", "categorie": "commande", 
                "titre": _("Nouvelle commande"),
                "texte": _("Nouvelle commande %(numero)s (table %(table)s)") % {
                    "numero": commande.numero_commande,
                    "table": commande.table.numero,
                },
                "date": date_notif,
            })

        paiements_reussis = Paiement.objects.filter(
            commande__restaurant=self.restaurant,
            commande__mode_paiement=Commande.ModePaiement.TABLE,
            statut=Paiement.Statut.REUSSI,
        ).select_related("commande").order_by("-date_creation")[:10]
            
      
        for paiement in paiements_reussis:
            mode = paiement.commande.get_mode_paiement_display() if paiement.commande else ""
            numero = paiement.commande.numero_commande if paiement.commande else ""
            notifications.append({
                "type": "info",
                "categorie": "paiement",
                "titre": _("Paiement reçu"),
                "texte": _("Paiement reçu pour la commande %(numero)s (%(mode)s)") % {
                    "numero": numero,
                    "mode": mode,
                },
                
                "date": paiement.date_creation,
            })

        abonnement = getattr(self.restaurant, "abonnement", None)
        if abonnement and abonnement.actif:
            essai = abonnement.est_essai()
            nom = _("essai gratuit") if essai else _("abonnement")
            reste = abonnement.date_expiration - maintenant
            if reste <= timedelta(0):
                notifications.append({
                    "type": "avertissement", "categorie": "abonnement",
                    "titre": _("Essai gratuit terminé") if essai else _("Abonnement expiré"),
                    "texte": _("Votre %(nom)s est terminé : l'accès au tableau de bord est suspendu. "
                               "Choisissez une offre pour continuer.") % {"nom": nom},
                    "date": abonnement.date_expiration,
                })
            elif reste <= timedelta(days=7):
                notifications.append({
                    "type": "avertissement", 
                    "categorie": "abonnement",
                    "titre": _("Fin de l'essai gratuit proche") if essai else _("Abonnement expirant bientôt"),
                    "texte": _("Votre %(nom)s se termine le %(date)s. Souscrivez pour éviter toute interruption.") % {
                        "nom": nom,
                        "date": timezone.localtime(abonnement.date_expiration).strftime("%d/%m/%Y"),
                    },
                    
                    "date": abonnement.date_expiration,
                })

        if not self.restaurant.peut_recevoir_paiements_en_ligne():
            notifications.append({
                "type": "avertissement",
                "categorie": "paiement",
                "titre": _("Paiement en ligne non configuré"),
                "texte": _(
                    "Vos clients ne peuvent pas encore payer en Mobile Money : "
                    "configurez votre compte FedaPay pour l'activer."
                ),
                "date": maintenant,
            })

        notifications.sort(key=lambda n: n["date"], reverse=True)

        # --- Filtre par période : soit une plage prédéfinie (?periode=7|30|90),
        #     soit des dates personnalisées (?du=YYYY-MM-DD&au=YYYY-MM-DD) ---
        periode = self.request.GET.get("periode", "7")
        date_debut_str = self.request.GET.get("du", "")
        date_fin_str = self.request.GET.get("au", "")

        if date_debut_str or date_fin_str:
            from datetime import datetime
            try:
                borne_debut = (
                    timezone.make_aware(datetime.strptime(date_debut_str, "%Y-%m-%d"))
                    if date_debut_str else None
                )
                borne_fin = (
                    timezone.make_aware(datetime.strptime(date_fin_str, "%Y-%m-%d")) + timedelta(days=1)
                    if date_fin_str else None
                )
                notifications = [
                    n for n in notifications
                    if (not borne_debut or n["date"] >= borne_debut)
                    and (not borne_fin or n["date"] < borne_fin)
                ]
            except ValueError:
                pass
        elif periode in self.PERIODES:
            seuil = maintenant - timedelta(days=self.PERIODES[periode])
            notifications = [n for n in notifications if n["date"] >= seuil]

        context["notifications"] = notifications
        context["periode_active"] = periode
        context["date_debut"] = date_debut_str
        context["date_fin"] = date_fin_str
        context["nb_total"] = len(notifications)
        context["nb_commandes"] = sum(1 for n in notifications if n["categorie"] == "commande")
        context["nb_paiements"] = sum(1 for n in notifications if n["categorie"] == "paiement")
        context["nb_abonnement"] = sum(1 for n in notifications if n["categorie"] == "abonnement")
        return context

# ---------------------------------------------------------------------------
# Profil
# ---------------------------------------------------------------------------


class ProfilView(RestaurantActifRequiredMixin, TemplateView):
    template_name = "front_admin/profil.html"

    def get_association(self):
        return RestaurantUtilisateur.objects.get(
            restaurant=self.restaurant, utilisateur=self.request.user
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["restaurant"] = self.restaurant
        context["association"] = self.get_association()
        context.setdefault("profil_form", ProfilForm(user=self.request.user, restaurant=self.restaurant))
        context.setdefault("password_form", PasswordChangeForm(user=self.request.user))
        return context

    def post(self, request, *args, **kwargs):
        action = request.POST.get("formulaire")

        if action == "profil":
            form = ProfilForm(request.POST, user=request.user, restaurant=self.restaurant)
            if form.is_valid():
                form.save()
                messages.success(request, _("Informations mises à jour."))
                return redirect("front_admin:profil")
            return self.render_to_response(self.get_context_data(profil_form=form))

        if action == "password":
            form = PasswordChangeForm(user=request.user, data=request.POST)
            if form.is_valid():
                user = form.save()
                update_session_auth_hash(request, user)
                messages.success(request, _("Mot de passe mis à jour."))
                return redirect("front_admin:profil")
            return self.render_to_response(self.get_context_data(password_form=form))

        if action == "photo":
            association = self.get_association()
            ancienne = association.photo_profil.name if association.photo_profil else None
            form = PhotoProfilForm(request.POST, request.FILES, instance=association)
            if form.is_valid() and request.FILES.get("photo_profil"):
                form.save()
                if ancienne and ancienne != association.photo_profil.name:
                    association.photo_profil.storage.delete(ancienne)  # évite les fichiers orphelins
                messages.success(request, _("Photo de profil mise à jour."))
            else:
                messages.error(request, _("Impossible d'utiliser cette image."))
            return redirect("front_admin:profil")

        if action == "photo_supprimer":
            association = self.get_association()
            if association.photo_profil:
                association.photo_profil.delete(save=True)  # supprime le fichier + vide le champ
                messages.success(request, _("Photo supprimée : l'icône par défaut est rétablie."))
            return redirect("front_admin:profil")    

        if action == "reset":
            if not request.user.email:
                messages.error(request, _("Aucune adresse e-mail n'est associée à ce compte."))
                return redirect("front_admin:profil")

            form = PasswordResetForm({"email": request.user.email})
            if form.is_valid():
                try:
                    form.save(
                        request=request,
                        use_https=request.is_secure(),
                        from_email=getattr(settings, "EMAIL_HOST_USER", None),
                        email_template_name="front_admin/emails/reinitialisation_email.txt",
                        subject_template_name="front_admin/emails/reinitialisation_sujet.txt",
                    )
                    messages.success(request, 
                        _("Un e-mail de réinitialisation a été envoyé à %(email)s.") % {"email": request.user.email},
                    )

                
                except Exception:
                    logger.exception("Échec de l'envoi de l'e-mail de réinitialisation")
                    messages.error(request, _("L'e-mail n'a pas pu être envoyé pour le moment."))
            return redirect("front_admin:profil")
                        
        return redirect("front_admin:profil")





# ---------------------------------------------------------------------------
# Abonnement
# ---------------------------------------------------------------------------


class AbonnementView(RestaurantActifRequiredMixin, TemplateView):
    template_name = "front_admin/abonnement.html"

    def _synchroniser_paiements_en_attente(self, abonnement):
        limite = timezone.now() - timedelta(hours=24)
        Paiement.objects.filter(
            abonnement=abonnement, statut=Paiement.Statut.EN_ATTENTE, date_creation__lt=limite
        ).update(statut=Paiement.Statut.ECHOUE)

        en_attente = (
            Paiement.objects.filter(abonnement=abonnement, statut=Paiement.Statut.EN_ATTENTE)
            .exclude(reference_externe="")
        )

        for paiement in en_attente:
            try:
                data = fedapay_client.recuperer_transaction(
                    settings.FEDAPAY_SECRET_KEY, paiement.reference_externe
                )
            except FedaPayError:
                continue
            trx = data.get("v1/transaction") or data.get("transaction") or {}
            statut = trx.get("status")
            if statut in ("approved", "transferred"):
                activer_abonnement_depuis_paiement(paiement, data)
            elif statut in ("declined", "canceled"):
                paiement.statut = Paiement.Statut.ECHOUE
                paiement.details = {**(paiement.details or {}), "fedapay": data}
                paiement.save(update_fields=["statut", "details"])

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        abonnement = getattr(self.restaurant, "abonnement", None)

        if abonnement:
            self._synchroniser_paiements_en_attente(abonnement)
            abonnement.refresh_from_db()

        context["abonnement"] = abonnement
        paiements_qs = (
            Paiement.objects.filter(abonnement=abonnement).order_by("-date_creation")
            if abonnement else Paiement.objects.none()
        )
        context["paiements_abonnement"] = paiements_qs[:4]
        context["nb_paiements_total"] = paiements_qs.count()
        context["plan_actuel"] = (
            abonnement.type_abonnement
            if abonnement and abonnement.actif and not abonnement.est_expire()
            else None
        )
        context["essai_disponible"] = self.restaurant.essai_disponible()
        context["en_essai"] = bool(abonnement and abonnement.est_valide() and abonnement.est_essai())
        context["duree_essai"] = DUREE_ESSAI_JOURS
        context["prix_mensuel"] = PRIX_ABONNEMENT[Abonnement.TypeAbonnement.MENSUEL]["montant"]
        context["prix_annuel"] = PRIX_ABONNEMENT[Abonnement.TypeAbonnement.ANNUEL]["montant"]
        return context

    def post(self, request, *args, **kwargs):
        type_choisi = request.POST.get("type_abonnement")
        abonnement = getattr(self.restaurant, "abonnement", None)

        # --- Essai gratuit : aucun paiement ---
        if type_choisi == Abonnement.TypeAbonnement.ESSAI:
            if not self.restaurant.essai_disponible():
                messages.error(request, _("L'essai gratuit n'est plus disponible pour ce restaurant."))
                return redirect("front_admin:abonnement")
            maintenant = timezone.now()
            valeurs = {
                "type_abonnement": Abonnement.TypeAbonnement.ESSAI,
                "montant": 0,
                "mode_paiement": "",
                "date_debut": maintenant,
                "date_expiration": maintenant + timedelta(days=DUREE_ESSAI_JOURS),
                "actif": True,
                "essai_utilise": True,
                "dernier_rappel": "",
            }
            if abonnement is None:
                Abonnement.objects.create(restaurant=self.restaurant, **valeurs)
            else:
                for champ, valeur in valeurs.items():
                    setattr(abonnement, champ, valeur)
                abonnement.save()
            messages.success(request, 
            
             _("Votre essai gratuit de %(jours)s jours a commencé.") % {"jours": DUREE_ESSAI_JOURS},
            )
            
            return redirect("front_admin:tableau_de_bord")

        # --- Abonnement payant ---
        if type_choisi not in PRIX_ABONNEMENT:
            messages.error(request, _("Offre invalide."))
            return redirect("front_admin:abonnement")

        if abonnement and abonnement.est_valide() and abonnement.type_abonnement == type_choisi:
            messages.info(request, _("Vous êtes déjà sur cette offre."))
            return redirect("front_admin:abonnement")
            

        if abonnement and abonnement.actif and abonnement.type_abonnement == type_choisi and not abonnement.est_expire():
            messages.info(request, _("Vous êtes déjà sur cette offre."))
            return redirect("front_admin:abonnement")

        infos = PRIX_ABONNEMENT[type_choisi]
        maintenant = timezone.now()

        # Seul un restaurant sans abonnement reçoit une ligne "vide" (inactive, déjà expirée).
        if abonnement is None:
            abonnement = Abonnement.objects.create(
                restaurant=self.restaurant,
                type_abonnement=type_choisi,
                montant=infos["montant"],
                mode_paiement="MOBILE_MONEY",
                date_debut=maintenant,
                date_expiration=maintenant,
                actif=False,
            )

        paiement = Paiement.objects.create(
            abonnement=abonnement,
            reference=f"ABO-{self.restaurant.slug}-{int(maintenant.timestamp())}",
            montant=infos["montant"],
            statut=Paiement.Statut.EN_ATTENTE,
            details={"type_abonnement": type_choisi},  # l'offre à appliquer une fois payé
        )

        try:
            resultat = fedapay_client.creer_transaction(
                settings.FEDAPAY_SECRET_KEY,
                description=f"Abonnement {Abonnement.TypeAbonnement(type_choisi).label} - {self.restaurant.nom}",
                montant=infos["montant"],
                callback_url=request.build_absolute_uri(reverse("front_admin:abonnement")),
                client_nom=self.restaurant.nom,
                client_telephone=self.restaurant.telephone,
            )
        except FedaPayError as exc:
            paiement.statut = Paiement.Statut.ECHOUE
            paiement.details = {**paiement.details, "erreur": str(exc)}
            paiement.save(update_fields=["statut", "details"])
            messages.error(request, 
                _("Le paiement n'a pas pu être initié auprès de FedaPay : %(erreur)s") % {"erreur": str(exc)},
                )
            
            return redirect("front_admin:abonnement")

        paiement.reference_externe = str(resultat["transaction_id"])
        paiement.save(update_fields=["reference_externe"])
        return redirect(resultat["url_paiement"])


class AbonnementRecuView(RestaurantActifRequiredMixin, View):
    """Reçu d'un paiement d'abonnement (uniquement si le paiement est réussi)."""

    def get(self, request, pk):
        paiement = get_object_or_404(
            Paiement, pk=pk,
            abonnement__restaurant=self.restaurant,
            statut=Paiement.Statut.REUSSI,
        )
        return render(request, "front_admin/abonnement_recu.html", {
            "paiement": paiement,
            "restaurant": self.restaurant,
        })



class HistoriquePaiementView(RestaurantActifRequiredMixin, ListView):
    """Historique complet des paiements d'abonnement (paginé, filtrable par statut)."""
    template_name = "front_admin/historique_paiement.html"
    context_object_name = "paiements"
    paginate_by = 10

    def get_queryset(self):
        abonnement = getattr(self.restaurant, "abonnement", None)
        if not abonnement:
            return Paiement.objects.none()
        qs = Paiement.objects.filter(abonnement=abonnement).order_by("-date_creation")
        statut = self.request.GET.get("statut", "")
        if statut in Paiement.Statut.values:
            qs = qs.filter(statut=statut)
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        abonnement = getattr(self.restaurant, "abonnement", None)
        toutes = (
            Paiement.objects.filter(abonnement=abonnement)
            if abonnement else Paiement.objects.none()
        )
        context["total_paiements"] = toutes.count()
        context["total_reussis"] = toutes.filter(statut=Paiement.Statut.REUSSI).count()
        context["montant_total"] = (
            toutes.filter(statut=Paiement.Statut.REUSSI).aggregate(t=Sum("montant"))["t"] or 0
        )
        context["statuts"] = Paiement.Statut.choices
        context["statut_actif"] = self.request.GET.get("statut", "")
        context["prix_annuel"] = PRIX_ABONNEMENT[Abonnement.TypeAbonnement.ANNUEL]["montant"]
        params = self.request.GET.copy()
        params.pop("page", None)
        context["querystring"] = params.urlencode()
        return context


  

class PaiementEnLigneView(RestaurantActifRequiredMixin, TemplateView):
    """
    Onglet "Paiement en ligne" du tableau de bord : le restaurant y
    renseigne sa PROPRE clé secrète FedaPay (et le secret de son propre
    webhook), pour que l'argent de ses commandes clients arrive directement
    sur son compte FedaPay - jamais sur celui de la plateforme (cf.
    backend/fedapay_client.py et CommandeCreateAPIView). Tant que ce n'est
    pas fait, ses clients ne peuvent payer qu'à table (cf. NotificationView
    et l'e-mail automatique envoyé à l'activation de l'abonnement, dans
    backend/views.py::PaiementWebhookAPIView).
    """
    template_name = "front_admin/paiement_en_ligne.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.setdefault("form", FedaPayConfigForm(restaurant=self.restaurant))
        context["configure"] = self.restaurant.peut_recevoir_paiements_en_ligne()
        context["url_webhook"] = self.request.build_absolute_uri(reverse("backend:paiement-webhook"))
        return context

    def post(self, request, *args, **kwargs):
        form = FedaPayConfigForm(request.POST, restaurant=self.restaurant)
        if form.is_valid():
            form.save()
            messages.success(request, _("Configuration FedaPay enregistrée. Le paiement en ligne est activé."))
            return redirect("front_admin:paiement_en_ligne")
        messages.error(request, _("Impossible d'enregistrer cette configuration : vérifiez les champs."))
        return self.render_to_response(self.get_context_data(form=form))



class CommandeTicketView(RestaurantActifRequiredMixin, View):
    def get(self, request, pk):
        commande = get_commande_pour_ticket(pk=pk, restaurant=self.restaurant)
        return render(request, "tickets/ticket.html", {
            "commande": commande,
            "lignes": commande.lignes.all(),
            "retour_url": reverse("front_admin:commande_detail", args=[commande.pk]),
        })


class CommandeDemanderPaiementMobileView(RestaurantActifRequiredMixin, View):
    """
    Déclenche la demande de paiement Mobile Money, une fois la commande
    servie seulement (jamais à la validation). Crée le Paiement en attente,
    puis initie la transaction FedaPay sur le compte du RESTAURANT.
    """

    def post(self, request, pk):
        commande = get_object_or_404(Commande, pk=pk, restaurant=self.restaurant)

        if commande.mode_paiement != Commande.ModePaiement.MOBILE_MONEY:
            messages.error(request, _("Cette commande n'est pas en paiement mobile."))
            return redirect("front_admin:commande_detail", pk=commande.pk)

        if commande.statut != Commande.Statut.SERVIE:
            messages.error(request, _("Le paiement mobile ne peut être demandé qu'une fois la commande servie."))
            return redirect("front_admin:commande_detail", pk=commande.pk)

        if commande.est_payee:
            messages.info(request, _("Cette commande est déjà payée."))
            return redirect("front_admin:commande_detail", pk=commande.pk)

        if not self.restaurant.peut_recevoir_paiements_en_ligne():
            messages.error(
                request,
               _("Configurez d'abord votre compte FedaPay (Paiement en ligne) avant de demander un paiement mobile."),
            )
            return redirect("front_admin:commande_detail", pk=commande.pk)

        paiement, _cree = Paiement.objects.get_or_create(
            commande=commande,
            defaults={
                "reference": f"MK-{commande.numero_commande}",
                "montant": commande.montant_total,
                "statut": Paiement.Statut.EN_ATTENTE,
            },
        )

        try:
            resultat = fedapay_client.creer_transaction(
                self.restaurant.get_fedapay_cle_secrete(),
                description=f"Commande {commande.numero_commande} - {self.restaurant.nom}",
                montant=paiement.montant,
                callback_url=request.build_absolute_uri(
                    reverse("front_admin:commande_detail", args=[commande.pk])
                ),
                client_email=commande.email_client,
                client_telephone=commande.telephone_client,
            )
        except FedaPayError as exc:
            messages.error(request, 
             _("Le paiement n'a pas pu être initié auprès de FedaPay : %(erreur)s") % {"erreur": str(exc)},
            )
           
            return redirect("front_admin:commande_detail", pk=commande.pk)

        paiement.reference_externe = str(resultat["transaction_id"])
        paiement.save(update_fields=["reference_externe"])

        messages.success(
            request,
            _("Demande de paiement envoyée. Lien à partager avec le client : %(url)s") % {"url": resultat['url_paiement']},
            extra_tags="persistant",
        )
        
        
        return redirect("front_admin:commande_detail", pk=commande.pk)

class TransactionsFedapayView(RestaurantActifRequiredMixin, ListView):
    """
    Historique des paiements en ligne (Mobile Money via FedaPay) des
    commandes du restaurant connecté. Ne montre QUE les paiements des
    commandes en mode MOBILE_MONEY (les commandes payées à table, encaissées
    manuellement dans CommandeEncaisserView, ne passent pas par FedaPay et
    n'ont donc pas leur place ici) ; les paiements d'abonnement (sur le
    compte de la plateforme, cf. AbonnementView) sont également exclus.

    Remarque : le modèle Paiement ne distingue pas TMoney/Flooz et ne stocke
    pas la commission prélevée par FedaPay (ces informations ne sont pas
    renvoyées par fedapay_client actuellement) : la page ne les affiche donc
    pas tant que ces champs n'existent pas.
    """
    template_name = "front_admin/transactions_fedapay.html"
    context_object_name = "transactions"
    paginate_by = 20

    def get_base_queryset(self):
        return Paiement.objects.filter(
            commande__restaurant=self.restaurant,
            commande__mode_paiement=Commande.ModePaiement.MOBILE_MONEY,
        )

    def get_queryset(self):
        queryset = (
            self.get_base_queryset()
            .select_related("commande")
            .order_by("-date_creation")
        )
        statut = self.request.GET.get("statut")
        if statut:
            queryset = queryset.filter(statut=statut)
        recherche = self.request.GET.get("q", "").strip()
        if recherche:
            queryset = queryset.filter(
                Q(reference__icontains=recherche)
                | Q(reference_externe__icontains=recherche)
                | Q(commande__numero_commande__icontains=recherche)
                | Q(commande__email_client__icontains=recherche)
                | Q(commande__telephone_client__icontains=recherche)
            )
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        toutes = self.get_base_queryset()

        context["stats"] = {
            "total_encaisse": toutes.filter(statut=Paiement.Statut.REUSSI).aggregate(total=Sum("montant"))["total"] or 0,
            "nombre_transactions": toutes.count(),
            "total_attente": toutes.filter(statut=Paiement.Statut.EN_ATTENTE).aggregate(total=Sum("montant"))["total"] or 0,
            "nombre_echouees": toutes.filter(statut=Paiement.Statut.ECHOUE).count(),
        }
        context["statut_actif"] = self.request.GET.get("statut", "")
        context["recherche"] = self.request.GET.get("q", "")

        trx_id = self.request.GET.get("trx")
        transactions_page = context.get("transactions")
        transaction_selectionnee = None
        if trx_id:
            transaction_selectionnee = toutes.select_related("commande").filter(pk=trx_id).first()
        elif transactions_page:
            transaction_selectionnee = transactions_page[0]
        context["transaction_selectionnee"] = transaction_selectionnee

        params = self.request.GET.copy()
        params.pop("page", None)
        params.pop("trx", None)   # ← à ajouter
        context["querystring"] = params.urlencode()
        return context

class NotificationsLiveView(RestaurantActifRequiredMixin, View):
    def get(self, request):
        visibles = Commande.objects.visibles_restaurant().filter(restaurant=self.restaurant)
        en_attente = visibles.filter(statut=Commande.Statut.EN_ATTENTE)
        return JsonResponse({
            "en_attente": en_attente.count(),
            "commandes": [
                {"id": c["id"], "numero": c["numero_commande"], "table": c["table__numero"]}
                for c in en_attente.order_by("-id")
                .values("id", "numero_commande", "table__numero")[:50]
            ],
        })


class ReinitialisationConfirmationView(PasswordResetConfirmView):
    """Page ouverte depuis le lien reçu par e-mail : l'utilisateur choisit son nouveau mot de passe."""
    template_name = "front_admin/reinitialisation_confirmation.html"
    success_url = reverse_lazy("front_admin:reinitialisation_terminee")


class ReinitialisationTermineeView(PasswordResetCompleteView):
    template_name = "front_admin/reinitialisation_terminee.html"


class MotDePasseOublieView(PasswordResetView):
    """Page où l'utilisateur déconnecté saisit son e-mail pour recevoir le lien."""
    template_name = "front_admin/mot_de_passe_oublie.html"
    email_template_name = "front_admin/emails/reinitialisation_email.txt"
    subject_template_name = "front_admin/emails/reinitialisation_sujet.txt"
    from_email = getattr(settings, "EMAIL_HOST_USER", None)
    success_url = reverse_lazy("front_admin:mot_de_passe_oublie_envoye")


class MotDePasseOublieEnvoyeView(PasswordResetDoneView):
    template_name = "front_admin/mot_de_passe_oublie_envoye.html"


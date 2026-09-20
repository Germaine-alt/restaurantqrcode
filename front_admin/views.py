# Create your views here.
"""
Vues de l'Administrateur (restaurant) : authentification, puis l'ensemble du
tableau de bord (commandes, menu, restaurant/tables, statistiques,
notifications, profil).
"""
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.views import LoginView
from django.db.models import F, Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.views import View
from django.views.generic import CreateView, ListView, TemplateView, UpdateView, DeleteView, DetailView

from backend.forms import (
    CategorieForm, ProduitForm, RestaurantForm, RestaurantPhotoForm, RestaurantTableCountForm,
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
)

from .forms import ConnexionAdminForm, InscriptionAdminForm
from .mixins import RestaurantActifRequiredMixin, ErreursFormulaireMixin
from .utils import generer_pdf_qr_codes, generer_qr_code


from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.views import LoginView
from django.core.mail import send_mail
from django.db.models import F, Sum


import calendar
from django.db.models import Count
from django.db.models.functions import TruncDate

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
    # success_url = reverse_lazy("front_admin:en_attente_activation")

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

        commandes = Commande.objects.filter(restaurant=self.restaurant)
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
        top_produits_qs = (
            LigneCommande.objects.filter(commande__restaurant=self.restaurant)
            .values("produit__nom")
            .annotate(total_quantite=Sum("quantite"))
            .order_by("-total_quantite")[:5]
        )
        top_produits = list(top_produits_qs)
        total_quantite_globale = sum(p["total_quantite"] for p in top_produits) or 0
        total_toutes_lignes = (
            LigneCommande.objects.filter(commande__restaurant=self.restaurant)
            .aggregate(total=Sum("quantite"))["total"] or 0
        )
        autres = max(total_toutes_lignes - total_quantite_globale, 0)
        base_pourcentage = total_toutes_lignes or 1
        for produit in top_produits:
            produit["pourcentage"] = round(produit["total_quantite"] / base_pourcentage * 100)
        context["top_produits"] = top_produits
        context["autres_pourcentage"] = round(autres / base_pourcentage * 100) if total_toutes_lignes else 0

        # Abonnement (statut, jours restants, progression)
        abonnement = getattr(self.restaurant, "abonnement", None)
        if abonnement:
            duree_totale = 365 if abonnement.type_abonnement == abonnement.TypeAbonnement.ANNUEL else 30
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
            Commande.objects.filter(restaurant=self.restaurant)
            .select_related("table")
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
                Q(numero_commande__icontains=recherche) | Q(table__numero__icontains=recherche)
            )
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        toutes = Commande.objects.filter(restaurant=self.restaurant)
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
        return context


class CommandeDetailView(RestaurantActifRequiredMixin, View):
    """Fiche détail d'une commande : produits, montant, et actions (statut, encaissement)."""

    def get(self, request, pk):
        commande = get_object_or_404(
            Commande.objects.select_related("table").prefetch_related("lignes__produit"),
            pk=pk, restaurant=self.restaurant,
        )
        return render(request, "front_admin/detail_commande.html", {"commande": commande})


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
            messages.success(request, f"Commande {commande.numero_commande} : statut mis à jour.")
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
        if commande.mode_paiement != Commande.ModePaiement.TABLE:
            messages.error(request, "Seules les commandes en paiement à table s'encaissent manuellement ici.")
            return redirect("front_admin:commande_detail", pk=commande.pk)

        Paiement.objects.update_or_create(
            commande=commande,
            defaults={
                "reference": f"TABLE-{commande.numero_commande}",
                "montant": commande.montant_total,
                "statut": Paiement.Statut.REUSSI,
            },
        )
        messages.success(request, f"Commande {commande.numero_commande} encaissée.")
        return redirect("front_admin:commande_detail", pk=commande.pk)


# ---------------------------------------------------------------------------
# Menu : catégories
# ---------------------------------------------------------------------------

class CategorieListView(RestaurantActifRequiredMixin, ListView):
    template_name = "front_admin/categorie.html"
    context_object_name = "categories"
    paginate_by = 6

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

    def form_invalid(self, form):
        for field, errors in form.errors.items():
            for error in errors:
                prefix = "" if field == "__all__" else f"{form.fields[field].label} : "
                messages.error(self.request, f"{prefix}{error}")
        return redirect("front_admin:categories")


class CategorieDeleteView(RestaurantActifRequiredMixin, DeleteView):
    model = Categorie
    success_url = reverse_lazy("front_admin:categories")
    http_method_names = ["post"]  # pas de page de confirmation, tout passe par la modale

    def get_queryset(self):
        # 404 si la catégorie n'appartient pas au restaurant connecté (isolation stricte)
        return Categorie.objects.filter(restaurant=self.restaurant)

    def post(self, request, *args, **kwargs):
        messages.success(request, "Catégorie supprimée avec succès.")
        return super().post(request, *args, **kwargs)
   




# ---------------------------------------------------------------------------
# Menu : produits
# ---------------------------------------------------------------------------





class ProduitListView(RestaurantActifRequiredMixin, ListView):
    template_name = "front_admin/produit.html"
    context_object_name = "produits"
    paginate_by = 6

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
            messages.error(request, "Créez d'abord une catégorie avant d'ajouter un produit.")
            return redirect("front_admin:categories")
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        form.instance.restaurant = self.restaurant
        messages.success(self.request, "Produit ajouté avec succès.")
        return super().form_valid(form)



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
        messages.success(self.request, "Produit modifié avec succès.")
        return super().form_valid(form)        


class ProduitDeleteView(RestaurantActifRequiredMixin, DeleteView):
    model = Produit
    success_url = reverse_lazy("front_admin:produits")
    http_method_names = ["post"]

    def get_queryset(self):
        return Produit.objects.filter(restaurant=self.restaurant)

    def post(self, request, *args, **kwargs):
        messages.success(request, "Produit supprimé avec succès.")
        return super().post(request, *args, **kwargs)




def _en_date(valeur):
    """Accepte un DateField ou un DateTimeField et renvoie toujours une date."""
    return valeur.date() if hasattr(valeur, "date") else valeur
 
 
class ProduitDetailView(RestaurantActifRequiredMixin, DetailView):
    """Fiche détail d'un produit (page à part)."""
    template_name = "front_admin/produit_detail.html"
    context_object_name = "produit"
 
    def get_queryset(self):
        # 404 si le produit n'appartient pas au restaurant connecté
        return Produit.objects.filter(restaurant=self.restaurant).select_related("categorie")
 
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
        messages.success(request, f"« {produit.nom} » est maintenant {etat}.")
        return redirect("front_admin:produit_detail", pk=produit.pk)
 











# ---------------------------------------------------------------------------
# Restaurant, tables et QR codes
# ---------------------------------------------------------------------------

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
        context.setdefault(
            "table_count_form",
            RestaurantTableCountForm(initial={"nombre_tables": self.restaurant.tables.count()}),
        )
        context["tables"] = self.restaurant.tables.order_by("numero")
        context.setdefault("photo_form", RestaurantPhotoForm())
        context["galerie"] = self.restaurant.galerie.all()
        return context

    def post(self, request, *args, **kwargs):
        if request.POST.get("formulaire") == "restaurant":
            form = RestaurantForm(request.POST, request.FILES, instance=self.restaurant)
            if form.is_valid():
                form.save()
                messages.success(request, "Informations du restaurant mises à jour.")
                return redirect("front_admin:restaurant")
            return self.render_to_response(self.get_context_data(restaurant_form=form))

        if request.POST.get("formulaire") == "tables":
            form = RestaurantTableCountForm(request.POST)
            if form.is_valid():
                nombre_souhaite = form.cleaned_data["nombre_tables"]
                existantes = set(self.restaurant.tables.values_list("numero", flat=True))
                a_creer = [n for n in range(1, nombre_souhaite + 1) if n not in existantes]

                for numero in a_creer:
                    table = RestaurantTable.objects.create(restaurant=self.restaurant, numero=numero)
                    generer_qr_code(table, request)

                if nombre_souhaite < self.restaurant.tables.count():
                    messages.success(
                        request,
                        f"{len(a_creer)} table(s) ajoutée(s). Pour réduire le nombre de tables, "
                        "supprimez les tables existantes une à une (impossible si des commandes "
                        "y sont déjà rattachées).",
                    )
                else:
                    messages.success(request, f"{len(a_creer)} table(s) ajoutée(s) avec leur QR code.")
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
                messages.success(request, "Photo ajoutée à la galerie.")
                return redirect("front_admin:restaurant")
            return self.render_to_response(self.get_context_data(photo_form=form))

        return redirect("front_admin:restaurant")


class RestaurantPhotoDeleteView(RestaurantActifRequiredMixin, View):
    """Suppression d'une photo de la galerie (isolation stricte : filtrée par restaurant connecté)."""

    def post(self, request, pk):
        photo = get_object_or_404(RestaurantPhoto, pk=pk, restaurant=self.restaurant)
        photo.delete()
        messages.success(request, "Photo supprimée.")
        return redirect("front_admin:restaurant")


class TablesQrPdfView(RestaurantActifRequiredMixin, View):
    """Téléchargement du PDF imprimable regroupant tous les QR codes de table."""

    def get(self, request, *args, **kwargs):
        tables = self.restaurant.tables.order_by("numero")
        buffer = generer_pdf_qr_codes(self.restaurant, tables)
        response = HttpResponse(buffer, content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="qr-codes-{self.restaurant.slug}.pdf"'
        return response


# ---------------------------------------------------------------------------
# Statistiques
# ---------------------------------------------------------------------------

class StatistiqueView(RestaurantActifRequiredMixin, TemplateView):
    template_name = "front_admin/statistic.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        maintenant = timezone.now()
        debut_jour = maintenant.replace(hour=0, minute=0, second=0, microsecond=0)
        debut_semaine = debut_jour - timedelta(days=debut_jour.weekday())
        debut_mois = debut_jour.replace(day=1)

        commandes = Commande.objects.filter(restaurant=self.restaurant)
        context["commandes_jour"] = commandes.filter(date_commande__gte=debut_jour).count()
        context["commandes_semaine"] = commandes.filter(date_commande__gte=debut_semaine).count()
        context["commandes_mois"] = commandes.filter(date_commande__gte=debut_mois).count()

        lignes_payees = LigneCommande.objects.filter(
            commande__restaurant=self.restaurant,
            commande__paiement__statut=Paiement.Statut.REUSSI,
        )
        context["chiffre_affaires"] = (
            lignes_payees.aggregate(total=Sum(F("quantite") * F("prix_unitaire")))["total"] or 0
        )

        context["produits_populaires"] = (
            LigneCommande.objects.filter(commande__restaurant=self.restaurant)
            .values("produit__nom")
            .annotate(total_quantite=Sum("quantite"))
            .order_by("-total_quantite")[:5]
        )

        context["abonnement"] = getattr(self.restaurant, "abonnement", None)
        return context


# ---------------------------------------------------------------------------
# Notifications (calculées à la volée - pas de modèle dédié pour l'instant)
# ---------------------------------------------------------------------------

class NotificationView(RestaurantActifRequiredMixin, TemplateView):
    """
    Pas de modèle Notification persistant à ce stade : les événements sont
    recalculés à chaque affichage à partir des commandes, paiements et de
    l'abonnement. À revoir si vous voulez marquer "lu"/archiver plus tard.
    """
    template_name = "front_admin/notification.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        maintenant = timezone.now()
        notifications = []

        commandes_attente = Commande.objects.filter(
            restaurant=self.restaurant, statut=Commande.Statut.EN_ATTENTE
        ).select_related("table").order_by("-date_commande")[:10]
        for commande in commandes_attente:
            notifications.append({
                "type": "info",
                "texte": f"Nouvelle commande {commande.numero_commande} (table {commande.table.numero})",
                "date": commande.date_commande,
            })

        paiements_reussis = Paiement.objects.filter(
            commande__restaurant=self.restaurant, statut=Paiement.Statut.REUSSI
        ).select_related("commande").order_by("-date_creation")[:10]
        for paiement in paiements_reussis:
            mode = paiement.commande.get_mode_paiement_display() if paiement.commande else ""
            numero = paiement.commande.numero_commande if paiement.commande else ""
            notifications.append({
                "type": "info",
                "texte": f"Paiement reçu pour la commande {numero} ({mode})",
                "date": paiement.date_creation,
            })

        abonnement = getattr(self.restaurant, "abonnement", None)
        if abonnement:
            if abonnement.date_expiration < maintenant:
                notifications.append({
                    "type": "avertissement",
                    "texte": "Votre abonnement est expiré : l'accès admin sera désactivé.",
                    "date": abonnement.date_expiration,
                })
            elif abonnement.date_expiration < maintenant + timedelta(days=7):
                notifications.append({
                    "type": "avertissement",
                    "texte": "Votre abonnement expire dans moins de 7 jours.",
                    "date": abonnement.date_expiration,
                })

        notifications.sort(key=lambda n: n["date"], reverse=True)
        context["notifications"] = notifications
        return context


# ---------------------------------------------------------------------------
# Profil
# ---------------------------------------------------------------------------

class ProfilView(RestaurantActifRequiredMixin, TemplateView):
    """Affichage du compte + changement de mot de passe (section 3.2)."""
    template_name = "front_admin/profil.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.setdefault("password_form", PasswordChangeForm(user=self.request.user))
        return context

    def post(self, request, *args, **kwargs):
        form = PasswordChangeForm(user=request.user, data=request.POST)
        if form.is_valid():
            user = form.save()
            update_session_auth_hash(request, user)  # évite une déconnexion immédiate
            messages.success(request, "Mot de passe mis à jour.")
            return redirect("front_admin:profil")
        return self.render_to_response(self.get_context_data(password_form=form))

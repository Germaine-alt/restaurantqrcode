"""
Vues publiques (aucune authentification) vues par le client après avoir
scanné le QR code de sa table. Le rendu initial (menu, détail produit) est
fait côté serveur directement depuis l'ORM ; le panier et le suivi de
commande sont gérés côté client (localStorage + fetch vers l'API DRF de
l'app backend), puisqu'il n'y a pas de compte client.
"""
from django.db.models import Prefetch
from django.views import View
import uuid
from django.shortcuts import get_object_or_404, redirect, render
from backend.models import Categorie, Commande, Produit, Restaurant, RestaurantTable
from django.http import JsonResponse
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import ensure_csrf_cookie

from backend.signals import get_commande_pour_ticket


class MenuView(View):
    """
    GET /menu/<token>/ - menu complet du restaurant. Toutes les catégories et
    leurs produits sont rendus côté serveur ; le changement d'onglet
    catégorie est géré en JS (affichage/masquage), sans rechargement.
    """

    def get(self, request, token):
        table = get_object_or_404(RestaurantTable, token=token, restaurant__actif=True)
        categories = (
            Categorie.objects.filter(restaurant=table.restaurant, active=True)
            .prefetch_related(
                Prefetch("produits", queryset=Produit.objects.filter(disponible=True))
            )
        )
        return render(request, "client/menu.html", {
            "restaurant": table.restaurant,
            "table": table,
            "categories": categories,
        })


class ProduitDetailView(View):
    """GET /menu/<token>/produit/<id>/ - fiche produit avec sélecteur de quantité."""

    def get(self, request, token, produit_id):
        table = get_object_or_404(RestaurantTable, token=token, restaurant__actif=True)
        produit = get_object_or_404(
            Produit, id=produit_id, restaurant=table.restaurant, disponible=True
        )
        return render(request, "client/detail_menu.html", {
            "restaurant": table.restaurant,
            "table": table,
            "produit": produit,
        })


class PanierView(View):
    """
    GET /menu/<token>/panier/ - le contenu du panier (localStorage) est
    rendu et géré entièrement en JS ; cette vue ne fournit que le restaurant/
    la table pour l'en-tête et l'appel à l'API de création de commande.
    """

    def get(self, request, token):
        table = get_object_or_404(RestaurantTable, token=token, restaurant__actif=True)
        return render(request, "client/panier.html", {
            "restaurant": table.restaurant,
            "table": table,
        })

@method_decorator(ensure_csrf_cookie, name="dispatch")   # pose le cookie csrftoken pour le fetch POST
class SuiviView(View):
    """GET /menu/<token>/suivi/ - statut des commandes passées depuis cette table (localStorage + API)."""

    def get(self, request, token):
        table = get_object_or_404(RestaurantTable, token=token, restaurant__actif=True)
        return render(request, "client/suivi.html", {
            "restaurant": table.restaurant,
            "table": table,
        })

class ConfirmationView(View):
    """
    GET /menu/<token>/confirmation/ - page affichée après la validation d'une
    commande. Le numéro, la date et le mode de paiement viennent du
    localStorage (enregistrés par la page panier) ; la vue ne fournit que
    le restaurant et la table.
    """

    def get(self, request, token):
        table = get_object_or_404(RestaurantTable, token=token, restaurant__actif=True)
        return render(request, "client/confirmation.html", {
            "restaurant": table.restaurant,
            "table": table,
        })






class CommandeAnnulerView(View):
    """POST /menu/<token>/commandes/<numero>/annuler/ - annule une commande non payée, en attente ou en préparation."""

    def post(self, request, token, numero):
        table = get_object_or_404(RestaurantTable, token=token, restaurant__actif=True)
        commande = get_object_or_404(
            Commande, numero_commande=numero, restaurant=table.restaurant
        )  # ajoute table=table si Commande a une FK vers la table

        if commande.statut == Commande.Statut.ANNULEE:
            return JsonResponse({"ok": True, "statut": commande.statut})
        if commande.est_payee:
            return JsonResponse({"erreur": "Cette commande est déjà payée."}, status=400)
        if commande.statut not in (Commande.Statut.EN_ATTENTE, Commande.Statut.EN_PREPARATION):
            return JsonResponse({"erreur": "Cette commande ne peut plus être annulée."}, status=400)

        commande.statut = Commande.Statut.ANNULEE
        commande.save(update_fields=["statut"])
        return JsonResponse({"ok": True, "statut": commande.statut})


        

class RestaurantInfosView(View):
    """
    GET /menu/<token>/infos/ - fiche du restaurant (adresse, téléphone, lien
    carte). Construite uniquement avec les champs existants sur Restaurant ;
    type_cuisine, horaires, description et galerie de photos n'existent pas
    encore dans le modèle (cf. TODO dans le template).
    """

    def get(self, request, token):
        table = get_object_or_404(RestaurantTable, token=token, restaurant__actif=True)
        return render(request, "client/infos.html", {
            "restaurant": table.restaurant,
            "table": table,
        })






class ApercuMenuView(View):
    """
    GET /menu/apercu/<restaurant_id>/ - vue réservée aux admins pour
    prévisualiser le menu sans scanner de QR code. Récupère (ou crée) une
    table "virtuelle" pour le restaurant, puis redirige vers l'URL client
    normale avec son token, afin de réutiliser exactement le même rendu.
    """

    def get(self, request, restaurant_id):
        restaurant = get_object_or_404(Restaurant, id=restaurant_id, actif=True)
        table, _ = RestaurantTable.objects.get_or_create(
            restaurant=restaurant,
            numero=0,
            defaults={"token": uuid.uuid4()},
        )
        return redirect("client:menu", token=table.token)





def ticket_client(request, numero_commande):
    commande = get_commande_pour_ticket(numero_commande=numero_commande)
    return render(request, "tickets/ticket.html", {
        "commande": commande,
        "lignes": commande.lignes.all(),
    })
    
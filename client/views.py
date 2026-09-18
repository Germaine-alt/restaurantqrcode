"""
Vues publiques (aucune authentification) vues par le client après avoir
scanné le QR code de sa table. Le rendu initial (menu, détail produit) est
fait côté serveur directement depuis l'ORM ; le panier et le suivi de
commande sont gérés côté client (localStorage + fetch vers l'API DRF de
l'app backend), puisqu'il n'y a pas de compte client.
"""
from django.db.models import Prefetch
from django.shortcuts import get_object_or_404, render
from django.views import View

from backend.models import Categorie, Produit, RestaurantTable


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


class SuiviView(View):
    """GET /menu/<token>/suivi/ - statut des commandes passées depuis cette table (localStorage + API)."""

    def get(self, request, token):
        table = get_object_or_404(RestaurantTable, token=token, restaurant__actif=True)
        return render(request, "client/suivi.html", {
            "restaurant": table.restaurant,
            "table": table,
        })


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

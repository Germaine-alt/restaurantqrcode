"""
Routes de l'app client. À inclure dans restaurantqrcode/urls.py SOUS LE
PRÉFIXE "menu/" - c'est ce préfixe que RestaurantTable.get_url_publique()
suppose déjà pour générer les QR codes :

    path("menu/", include("client.urls")),
"""
from django.urls import path

from . import views

app_name = "client"

urlpatterns = [
    path("<uuid:token>/", views.MenuView.as_view(), name="menu"),
    path("<uuid:token>/produit/<int:produit_id>/", views.ProduitDetailView.as_view(), name="produit_detail"),
    path("<uuid:token>/panier/", views.PanierView.as_view(), name="panier"),
    path("<uuid:token>/suivi/", views.SuiviView.as_view(), name="suivi"),
    path("<uuid:token>/infos/", views.RestaurantInfosView.as_view(), name="infos"),
    path("<uuid:token>/confirmation/", views.ConfirmationView.as_view(), name="confirmation"),

    path("apercu/<int:restaurant_id>/", views.ApercuMenuView.as_view(), name="apercu"),
    path("<uuid:token>/commandes/<str:numero>/annuler/", views.CommandeAnnulerView.as_view(), name="commande_annuler"),


    # Ticket
    path("commande/<str:numero_commande>/ticket/", views.ticket_client, name="ticket_client"),
        
]

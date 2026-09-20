"""
Routes de l'app front_admin. À inclure dans restaurantqrcode/urls.py, par
exemple :

    path("admin-restaurant/", include("front_admin.urls")),
"""
from django.urls import path

from . import views

app_name = "front_admin"

urlpatterns = [
    # Authentification
    path("inscription/", views.InscriptionAdminView.as_view(), name="inscription"),
    path("connexion/", views.ConnexionAdminView.as_view(), name="connexion"),
    path("deconnexion/", views.deconnexion, name="deconnexion"),
    path("en-attente-activation/", views.en_attente_activation, name="en_attente_activation"),

    # Tableau de bord
    path("tableau-de-bord/", views.TableauDeBordView.as_view(), name="tableau_de_bord"),
    path("commandes/", views.CommandeHistoriqueView.as_view(), name="commandes"),
    path("commandes/<int:pk>/", views.CommandeDetailView.as_view(), name="commande_detail"),
    path("commandes/<int:pk>/statut/", views.CommandeChangerStatutView.as_view(), name="commande_changer_statut"),
    path("commandes/<int:pk>/encaisser/", views.CommandeEncaisserView.as_view(), name="commande_encaisser"),

    # Menu
    path("categories/", views.CategorieListView.as_view(), name="categories"),
    path("categories/ajouter/", views.CategorieCreateView.as_view(), name="categorie_creer"),
    path("categories/<int:pk>/modifier/", views.CategorieUpdateView.as_view(), name="categorie_modifier"),
    path("categories/<int:pk>/supprimer/", views.CategorieDeleteView.as_view(), name="categorie_supprimer"),  # ← à ajouter
    path("produits/", views.ProduitListView.as_view(), name="produits"),
    path("produits/ajouter/", views.ProduitCreateView.as_view(), name="produit_creer"),
    path("produits/<int:pk>/modifier/", views.ProduitUpdateView.as_view(), name="produit_modifier"),
    path("produits/<int:pk>/supprimer/", views.ProduitDeleteView.as_view(), name="produit_supprimer"),  # ← à ajouter
    path("produits/<int:pk>/", views.ProduitDetailView.as_view(), name="produit_detail"),
    path("produits/<int:pk>/disponibilite/", views.ProduitBasculerDisponibiliteView.as_view(), name="produit_basculer"),
    
    
    # Restaurant, tables, QR codes
    path("restaurant/", views.RestaurantSettingsView.as_view(), name="restaurant"),
    path("restaurant/tables/qr-codes.pdf", views.TablesQrPdfView.as_view(), name="tables_qr_pdf"),
    path("restaurant/galerie/<int:pk>/supprimer/", views.RestaurantPhotoDeleteView.as_view(), name="galerie_supprimer"),

    # Statistiques, notifications, profil
    path("statistiques/", views.StatistiqueView.as_view(), name="statistiques"),
    path("notifications/", views.NotificationView.as_view(), name="notifications"),
    path("profil/", views.ProfilView.as_view(), name="profil"),
]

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
    # Réinitialisation du mot de passe (accessibles sans connexion)
    path("mot-de-passe/reinitialiser/<uidb64>/<token>/", views.ReinitialisationConfirmationView.as_view(), name="reinitialisation_confirmation"),
    path("mot-de-passe/reinitialise/", views.ReinitialisationTermineeView.as_view(), name="reinitialisation_terminee"),
    
    path("mot-de-passe-oublie/", views.MotDePasseOublieView.as_view(), name="mot_de_passe_oublie"),
    path("mot-de-passe-oublie/envoye/", views.MotDePasseOublieEnvoyeView.as_view(), name="mot_de_passe_oublie_envoye"),
    
    # Tableau de bord
    path("tableau-de-bord/", views.TableauDeBordView.as_view(), name="tableau_de_bord"),
    path("commandes/", views.CommandeHistoriqueView.as_view(), name="commandes"),
    path("commandes/<int:pk>/", views.CommandeDetailView.as_view(), name="commande_detail"),
    path("commandes/<int:pk>/statut/", views.CommandeChangerStatutView.as_view(), name="commande_changer_statut"),
    path("commandes/<int:pk>/encaisser/", views.CommandeEncaisserView.as_view(), name="commande_encaisser"),
    path("commandes/<int:pk>/annuler/", views.CommandeAnnulerView.as_view(), name="commande_annuler"),
    path("commandes/<int:pk>/demander-paiement-mobile/", views.CommandeDemanderPaiementMobileView.as_view(), name="commande_demander_paiement_mobile"),
    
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
    path("produits/<int:pk>/photos/ajouter/", views.ProduitPhotoAjouterView.as_view(), name="produit_photo_ajouter"),
    path("produits/photos/<int:pk>/supprimer/", views.ProduitPhotoSupprimerView.as_view(), name="produit_photo_supprimer"),    
    path("produits/photos/<int:pk>/definir-principale/", views.ProduitPhotoDefinirPrincipaleView.as_view(), name="produit_photo_definir_principale"),
    
    # Restaurant, tables, QR codes
    path("restaurant/", views.RestaurantSettingsView.as_view(), name="restaurant"),
    path("restaurant/tables/qr-codes.pdf", views.TablesQrPdfView.as_view(), name="tables_qr_pdf"),
    path("restaurant/galerie/<int:pk>/supprimer/", views.RestaurantPhotoDeleteView.as_view(), name="galerie_supprimer"),
    path("restaurant/galerie/<int:pk>/principale/", views.RestaurantPhotoDefinirPrincipaleView.as_view(), name="galerie_principale"),
    
    # Statistiques, notifications, profil, abonnement, paiement en ligne
    path("statistiques/", views.StatistiqueView.as_view(), name="statistiques"),
    path("statistiques/export/", views.StatistiqueExportView.as_view(), name="statistique_export"),
    path("notifications/", views.NotificationView.as_view(), name="notifications"),
    path("notifications/live/", views.NotificationsLiveView.as_view(), name="notifications_live"),
    path("profil/", views.ProfilView.as_view(), name="profil"),
    path("abonnement/", views.AbonnementView.as_view(), name="abonnement"),
    path("abonnement/historique/", views.HistoriquePaiementView.as_view(), name="historique_paiement"),
    path("abonnement/recu/<int:pk>/", views.AbonnementRecuView.as_view(), name="abonnement_recu"),
    path("paiement-en-ligne/", views.PaiementEnLigneView.as_view(), name="paiement_en_ligne"),
    path("tables_qrcode/", views.TableQrCodeView.as_view(), name="tables_qrcode"),
    path("transactions/", views.TransactionsFedapayView.as_view(), name="transactions_fedapay"),

    # Tickets
    path("commandes/<int:pk>/ticket/", views.CommandeTicketView.as_view(), name="ticket_admin"),

]
from django.urls import path

from . import views

app_name = "backend"

urlpatterns = [
    # Client (public, sans authentification)
    path("menu/<uuid:token>/", views.MenuPublicAPIView.as_view(), name="menu-public"),
    path("commandes/<uuid:token>/", views.CommandeCreateAPIView.as_view(), name="commande-create"),
    path("commandes/suivi/<str:numero_commande>/", views.CommandeDetailAPIView.as_view(), name="commande-detail"),

    # Admin (authentifié, isolé par restaurant)
    path("admin/commandes/", views.CommandesAdminListAPIView.as_view(), name="commandes-admin-list"),
    path("admin/commandes/<int:pk>/statut/", views.CommandeStatutUpdateAPIView.as_view(), name="commande-statut"),
    path("admin/paiement/configurer/", views.RestaurantFedaPayConfigAPIView.as_view(), name="paiement-configurer"),
    path("admin/abonnement/paiement/", views.AbonnementPaiementInitierAPIView.as_view(), name="abonnement-paiement"),

    # Paiement
    path("paiements/webhook/", views.PaiementWebhookAPIView.as_view(), name="paiement-webhook"),
]
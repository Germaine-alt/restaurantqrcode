"""
Routes de l'app front_super_admin. À inclure dans restaurantqrcode/urls.py :

    path("super-admin/", include("front_super_admin.urls")),
"""
from django.urls import path
from . import views
from .views_statistiques import StatistiqueView

app_name = "front_super_admin"

urlpatterns = [
    # Authentification
    path("connexion/", views.ConnexionSuperAdminView.as_view(), name="connexion"),
    path("deconnexion/", views.deconnexion, name="deconnexion"),

    # Tableau de bord
    path("tableau-de-bord/", views.TableauDeBordView.as_view(), name="tableau_de_bord"),

    # Restaurants
    path("restaurants/", views.RestaurantsListView.as_view(), name="restaurants"),
    path("restaurants/<int:pk>/basculer-actif/", views.RestaurantToggleActifView.as_view(), name="restaurant_toggle_actif"),

    # Utilisateurs (comptes admin)
    path("utilisateurs/", views.UtilisateursView.as_view(), name="utilisateurs"),
    path("utilisateurs/<int:pk>/reinitialiser-mot-de-passe/", views.UtilisateurResetPasswordView.as_view(), name="utilisateur_reset_password"),

    # Abonnements
    path("abonnements/", views.AbonnementsListView.as_view(), name="abonnements"),
    path("abonnements/<int:restaurant_pk>/gerer/", views.AbonnementGererView.as_view(), name="abonnement_gerer"),
    path("abonnements/<int:restaurant_pk>/prolonger/", views.AbonnementProlongerView.as_view(), name="abonnement_prolonger"),
    path("abonnements/<int:restaurant_pk>/toggle/", views.AbonnementToggleView.as_view(), name="abonnement_toggle"),

    # Statistiques et notifications
    path("statistiques/", StatistiqueView.as_view(), name="statistiques"),
    path("notifications/", views.NotificationView.as_view(), name="notifications"),

    # Messages du formulaire de contact
    path("messages/", views.ListeMessagesContactView.as_view(), name="liste_messages_contact"),
    path("messages/marquer-lus/", views.MessagesMarquerLusView.as_view(), name="messages_marquer_lus"),
]
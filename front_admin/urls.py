"""
Routes de l'app front_admin. À inclure dans restaurantqrcode/urls.py, par
exemple :

    path("admin-restaurant/", include("front_admin.urls")),
"""
from django.urls import path

from . import views

app_name = "front_admin"

urlpatterns = [
    path("inscription/", views.InscriptionAdminView.as_view(), name="inscription"),
    path("connexion/", views.ConnexionAdminView.as_view(), name="connexion"),
    path("deconnexion/", views.deconnexion, name="deconnexion"),
    path("en-attente-activation/", views.en_attente_activation, name="en_attente_activation"),
    path("tableau-de-bord/", views.TableauDeBordView.as_view(), name="tableau_de_bord"),
]
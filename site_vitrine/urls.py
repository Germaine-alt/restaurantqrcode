from django.urls import path
from . import views

app_name = "site_vitrine"
urlpatterns = [
    path("", views.accueil, name="accueil"),
    path("a-propos/", views.apropos, name="a_propos"),
    path("services/", views.services, name="services"),
    path("tarifs/", views.tarif, name="tarifs"),
    path("contact/", views.contact, name="contact"),
    path("faq/", views.faq, name="faq"),
    path("newsletter/", views.newsletter_inscription, name="newsletter"),

]

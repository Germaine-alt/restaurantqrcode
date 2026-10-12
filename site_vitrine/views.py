import logging

from django.contrib import messages
from django.conf import settings
from django.core.mail import EmailMessage
from django.shortcuts import redirect, render
from django.core.mail import send_mail


from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.http import HttpResponseNotAllowed
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from backend.models import MessageContact, AbonneNewsletter


from .forms import ContactForm

logger = logging.getLogger(__name__)


def accueil(request):
    return render(request, "site_vitrine/accueil.html")


def apropos(request):
    return render(request, "site_vitrine/a_propos.html")


def services(request):
    return render(request, "site_vitrine/services.html")


def tarif(request):
    return render(request, "site_vitrine/tarifs.html")



def contact(request):
    if request.method == "POST":
        form = ContactForm(request.POST)
        if form.is_valid():
            data = form.cleaned_data

            # 1. Sauvegarde en Base de Données (MySQL)
            message_bdd = MessageContact.objects.create(
                nom=data['nom'],
                restaurant=data['restaurant'],
                email=data['email'],
                message=data['message']
            )

            # 2. Préparation de l'e-mail
            email = EmailMessage(
                subject=f"Nouveau message de contact de {data['nom']}",
                body=(
                    f"Nom : {data['nom']}\n"
                    f"Restaurant : {data['restaurant'] or 'Non renseigné'}\n"
                    f"E-mail : {data['email']}\n\n"
                    f"Message :\n{data['message']}"
                ),
                from_email=settings.DEFAULT_FROM_EMAIL,
                to=[settings.CONTACT_EMAIL],
                reply_to=[data["email"]],
            )
            try:
                email.send()
            except OSError:
                logger.exception("Impossible d'envoyer le message de contact.")
                messages.error(
                    request,
                    "L'envoi par e-mail a échoué, mais votre message a été enregistré. Nous reviendrons vers vous.",
                )
                return redirect("site_vitrine:contact")
            else:
                messages.success(
                    request,
                    "Votre message a bien été envoyé. Nous vous répondons sous 24h.",
                )
                return redirect("site_vitrine:contact")
    else:
        form = ContactForm()
    return render(request, "site_vitrine/contact.html", {"form": form})


def faq(request):
    return render(request, "site_vitrine/faq.html")


def newsletter_inscription(request):
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])

    # retour sur la page d'où vient l'utilisateur (sécurisé), ancre sur le footer
    destination = request.POST.get("next", "")
    if not url_has_allowed_host_and_scheme(destination, allowed_hosts={request.get_host()}):
        destination = "/"
    destination = destination.split("#")[0] + "#newsletter"

    email = request.POST.get("email", "").strip().lower()
    try:
        validate_email(email)
    except ValidationError:
        messages.error(request, _("Veuillez saisir une adresse e-mail valide."),
                       extra_tags="newsletter")
        return redirect(destination)

    abonne, cree = AbonneNewsletter.objects.get_or_create(email=email)

    if not cree and abonne.actif:
        messages.info(request, _("Cette adresse est déjà abonnée à notre newsletter."),
                      extra_tags="newsletter")
        return redirect(destination)

    if not cree:  # ré-abonnement
        abonne.actif = True
        abonne.save(update_fields=["actif"])

    # e-mail de remerciement (n'empêche pas l'inscription s'il échoue)
    try:
        send_mail(
            subject=_("Merci de votre abonnement à MenuKlik"),
            message=_(
                "Bonjour,\n\n"
                "Merci de vous être abonné à la newsletter de MenuKlik !\n"
                "Vous recevrez bientôt nos actualités et nos offres spéciales.\n\n"
                "L'équipe MenuKlik"
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[email],
            fail_silently=False,
        )
    except OSError:
        logger.exception("Impossible d'envoyer l'e-mail de remerciement newsletter.")

    messages.success(
        request,
        _("Merci de vous être abonné ! Vous recevrez bientôt nos actualités et nos offres."),
        extra_tags="newsletter",
    )
    return redirect(destination)
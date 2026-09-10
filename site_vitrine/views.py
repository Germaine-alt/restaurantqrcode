import logging

from django.contrib import messages
from django.conf import settings
from django.core.mail import EmailMessage
from django.shortcuts import redirect, render

from django.core.mail import send_mail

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
                    "L'envoi a échoué. Réessayez plus tard ou contactez-nous par e-mail.",
                )
            else:
                messages.success(
                    request,
                    "Votre message a bien été envoyé. Nous vous répondons sous 24h.",
                )
                return redirect("site_vitrine:contact")
    else:
        form = ContactForm()
    return render(request, "site_vitrine/contact.html", {"form": form})





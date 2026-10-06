"""
Génération des QR codes de table (image PNG stockée sur RestaurantTable.qr_code)
et du PDF imprimable regroupant l'ensemble des QR codes d'un restaurant, numérotés.

Nécessite : pip install qrcode pillow reportlab
"""
import io

import qrcode
from django.core.files.base import ContentFile
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas
from backend.models import Commande, RestaurantUtilisateur, Abonnement,Restaurant
from restaurantqrcode import settings
from django.conf import settings


def generer_qr_code(table, request):
    url = f"{settings.SITE_BASE_URL}{table.get_url_publique()}"
    image = qrcode.make(url)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    table.qr_code.save(f"table_{table.numero}.png", ContentFile(buffer.getvalue()), save=True)
       

# def generer_qr_code(table, request):
#     """
#     Génère (ou régénère) l'image QR code d'une table à partir de son URL
#     publique (basée sur le token imprévisible, cf. RestaurantTable.token) et
#     l'enregistre directement sur le modèle.
#     """
#     url = request.build_absolute_uri(table.get_url_publique())
#     image = qrcode.make(url)
#     buffer = io.BytesIO()
#     image.save(buffer, format="PNG")
#     table.qr_code.save(f"table_{table.numero}.png", ContentFile(buffer.getvalue()), save=True)


def generer_pdf_qr_codes(restaurant, tables):
    """
    Construit un PDF imprimable (A4, 3x4 QR codes par page) avec un QR code
    par table, numéroté - pour l'affichage en salle.

    Limite connue : utilise table.qr_code.path, donc suppose un stockage
    fichier local (FileSystemStorage). À adapter si vous passez à un stockage
    distant (S3, etc.) - lire le contenu via .open()/.read() à la place.
    """
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    page_width, page_height = A4

    cols, rows = 3, 4
    marge = 15 * mm
    cell_w = (page_width - 2 * marge) / cols
    cell_h = (page_height - 2 * marge) / rows
    qr_size = min(cell_w, cell_h) - 20 * mm

    def dessiner_entete():
        pdf.setFont("Helvetica-Bold", 14)
        pdf.drawString(marge, page_height - marge + 5, f"QR codes - {restaurant.nom}")

    dessiner_entete()

    for index, table in enumerate(tables):
        position_page = index % (cols * rows)
        if index > 0 and position_page == 0:
            pdf.showPage()
            dessiner_entete()

        col = position_page % cols
        row = position_page // cols
        x = marge + col * cell_w
        y = page_height - marge - (row + 1) * cell_h

        if table.qr_code:
            pdf.drawImage(
                table.qr_code.path,
                x + (cell_w - qr_size) / 2,
                y + (cell_h - qr_size) / 2 + 10,
                width=qr_size,
                height=qr_size,
            )
        pdf.setFont("Helvetica", 10)
        pdf.drawCentredString(x + cell_w / 2, y + 8, f"Table {table.numero}")

    pdf.save()
    buffer.seek(0)
    return buffer


def notifications_commandes(request):
    """
    Rend `nombre_en_attente` disponible dans tous les templates,
    pour le badge de la sidebar (voir base.html).
    """
    if not request.user.is_authenticated:
        return {}

    association = (
        RestaurantUtilisateur.objects.filter(utilisateur=request.user)
        .select_related("restaurant")
        .first()
    )
    if not association or not association.restaurant.actif:
        return {}

    nombre_en_attente = Commande.objects.filter(
        restaurant=association.restaurant,
        statut=Commande.Statut.EN_ATTENTE,
    ).count()

    return {"nombre_en_attente": nombre_en_attente}



def abonnement_restaurant(request):
    """
    Rend `abonnement` disponible dans tous les templates
    (carte "Abonnement Premium" de la sidebar, voir base.html).
    """
    if not request.user.is_authenticated:
        return {}

    association = (
        RestaurantUtilisateur.objects.filter(utilisateur=request.user)
        .select_related("restaurant")
        .first()
    )
    if not association:
        return {}

    abonnement = (
        Abonnement.objects.filter(restaurant=association.restaurant)
        .order_by("-date_expiration")
        .first()
    )
    return {
        "abonnement": abonnement,
        "abonnement_actif": bool(abonnement and abonnement.actif and not abonnement.est_expire()),
    }






def _get_association(request):
    """Association utilisateur <-> restaurant, mise en cache sur la requête."""
    if not hasattr(request, "_association_cache"):
        request._association_cache = (
            RestaurantUtilisateur.objects.filter(utilisateur=request.user)
            .select_related("restaurant")
            .first()
        )
    return request._association_cache


def profil_utilisateur(request):
    """Rend `association` (donc `association.photo_profil`) disponible partout (topbar de base.html)."""
    if not request.user.is_authenticated:
        return {}
    association = _get_association(request)
    return {"association": association} if association else {}

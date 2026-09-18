"""
Réinitialisation de mot de passe sans envoi d'e-mail : le Super Administrateur
génère un mot de passe temporaire, affiché une seule fois à l'écran, à
communiquer lui-même à l'admin du restaurant.
"""
from django.utils.crypto import get_random_string
from datetime import timedelta
from django.utils import timezone
from backend.models import Restaurant, Abonnement, MessageContact



def generer_mot_de_passe_temporaire():
    # évite les caractères ambigus (0/O, 1/l/I) pour une communication orale/écrite plus sûre
    alphabet = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ23456789"
    return get_random_string(12, allowed_chars=alphabet)

    

def notifications_super_admin(request):
    # Sécurité : on ne calcule le compteur que pour le superadmin connecté
    if not request.user.is_authenticated or not request.user.is_superuser:
        return {}

    maintenant = timezone.now()
    total_notifications = 0

    # 1. Nouvelles inscriptions (14 derniers jours)
    total_notifications += Restaurant.objects.filter(date_creation__gte=maintenant - timedelta(days=14)).count()

    # 2. Nouveaux abonnements (14 derniers jours)
    total_notifications += Abonnement.objects.filter(date_debut__gte=maintenant - timedelta(days=14)).count()

    # 3. Abonnements expirés OU expirant dans les 7 jours
    total_notifications += Abonnement.objects.filter(
        actif=True, 
        date_expiration__lt=maintenant + timedelta(days=7)
    ).count()

    # 4. Tous les messages de contact non lus
    total_notifications += MessageContact.objects.filter(lu=False).count()

    return {
        'notifications_count': total_notifications
    }

from django.db.models.signals import pre_save
from django.dispatch import receiver
from django.core.mail import send_mail
from django.conf import settings
from .models import Restaurant, RestaurantUtilisateur,Commande
from django.shortcuts import get_object_or_404



@receiver(pre_save, sender=Restaurant)
def notifier_activation_restaurant(sender, instance, **kwargs):
    # Si le restaurant possède déjà un ID en Base de Données (ce n'est pas une création)
    if instance.id:
        try:
            # On récupère la version actuelle stockée en BDD avant la modification
            ancien_statut = Restaurant.objects.get(pk=instance.id).actif
            
            # Si le statut passe de False (Inactif) à True (Actif)
            if not ancien_statut and instance.actif:
                # Récupérer l'administrateur principal lié à ce restaurant
                association = RestaurantUtilisateur.objects.filter(
                    restaurant=instance, 
                    est_principal=True
                ).select_related('utilisateur').first()
                
                if association and association.utilisateur.email:
                    user = association.utilisateur
                    
                    # Configuration de l'e-mail
                    subject = f"Votre restaurant {instance.nom} est désormais actif sur MenuKlik !"
                    body = (
                        f"Bonjour {user.username},\n\n"
                        f"Bonne nouvelle ! Votre restaurant '{instance.nom}' a été validé et activé par notre équipe.\n"
                        f"Vous pouvez dès à présent vous connecter et accéder à votre tableau de bord pour configurer vos QR codes et votre carte.\n\n"
                        f"L'équipe MenuKlik"
                    )
                    
                    send_mail(
                        subject=subject,
                        message=body,
                        from_email=getattr(settings, "DEFAULT_FROM_EMAIL", None),
                        recipient_list=[user.email],
                        fail_silently=True,  # Évite de bloquer l'enregistrement en BDD si le serveur mail échoue
                    )
        except Restaurant.DoesNotExist:
            pass




def get_commande_pour_ticket(**filtres):
    return get_object_or_404(
        Commande.objects.visibles_restaurant()
        .select_related("restaurant", "table", "paiement")
        .prefetch_related("lignes__produit"),
        **filtres,
    )
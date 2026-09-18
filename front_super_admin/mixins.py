"""
Mixin partagé par les vues (templates) réservées au Super Administrateur.
Contrairement à front_admin, il n'y a pas de notion de "restaurant actif" ici
- l'accès repose uniquement sur request.user.is_superuser (compte créé via
createsuperuser ou l'admin Django, pas d'auto-inscription pour ce rôle).
"""
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin

from backend.models import MessageContact


class SuperAdminRequiredMixin(LoginRequiredMixin, UserPassesTestMixin):
    login_url = "front_super_admin:connexion"

    def test_func(self):
        return self.request.user.is_superuser

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.setdefault("messages_non_lus", MessageContact.objects.filter(lu=False).count())
        return context

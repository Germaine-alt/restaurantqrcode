from django.apps import AppConfig


class BackendConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'backend'


    def ready(self):
        # Importation des signaux au démarrage de Django
        import backend.signals

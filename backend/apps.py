import os
import ngrok
from django.apps import AppConfig


def connect_ngrok():
    forwarder = ngrok.forward(
        "localhost:8000",
        authtoken_from_env=True,
        domain="bolster-trustable-unsheathe.ngrok-free.dev",
    )
    print(f"Available at: {forwarder.url()}")


class BackendConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "backend"

    def ready(self):
        if os.environ.get("RUN_MAIN") == "true":
            connect_ngrok()
        # Importation des signaux
        import backend.signals
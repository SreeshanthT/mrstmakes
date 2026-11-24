from django.apps import AppConfig


class FulfilmentConfig(AppConfig):
    name = "apps.fulfilment"
    label = "fulfilment"

    def ready(self):
        from .hooks import register_handlers

        register_handlers()

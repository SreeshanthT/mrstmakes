from django.apps import AppConfig


class StoreConfig(AppConfig):
    name = "apps.store"
    label = "store"

    def ready(self):
        from .hooks import register_handlers

        register_handlers()

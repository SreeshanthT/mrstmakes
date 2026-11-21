from django.apps import AppConfig


class CoreConfig(AppConfig):
    name = "apps.core"
    label = "core"

    def ready(self):
        from mstmakes.celery import warn_if_eager_in_production

        warn_if_eager_in_production()

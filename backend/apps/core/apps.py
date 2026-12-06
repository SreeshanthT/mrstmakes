from django.apps import AppConfig


class CoreConfig(AppConfig):
    name = "apps.core"
    label = "core"

    def ready(self):
        from mstmakes.celery import warn_if_eager_in_production

        warn_if_eager_in_production()

        from django.db.models.signals import post_migrate

        # after every app, not just core: an app migrated later adds its permissions later
        post_migrate.connect(_sync_roles_after_migrate, dispatch_uid="core.sync_roles")


def _sync_roles_after_migrate(**kwargs):
    """Django adds new permissions after every migrate; the Owner group must hold them too.
    Other groups are left as the Owner set them (create_roles --reset restores the defaults)."""
    from .roles import sync_roles

    sync_roles()

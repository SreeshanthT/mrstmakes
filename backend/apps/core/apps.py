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


def _sync_roles_after_migrate(sender=None, **kwargs):
    """Django adds new permissions after every migrate; the Owner group must hold them too.
    Other groups are left as the Owner set them (create_roles --reset restores the defaults).

    post_migrate is sent once per app, in app order, and each app's permissions are created by its own signal.
    So the sync runs on the last app's signal only, when every permission exists: run on an earlier one, a group
    that has to be created (an empty database, or one a test flushed) would name permissions not created yet."""
    from django.apps import apps

    with_models = [config for config in apps.get_app_configs() if config.models_module is not None]
    if sender is not None and with_models and sender is not with_models[-1]:
        return
    from .roles import sync_roles

    sync_roles()

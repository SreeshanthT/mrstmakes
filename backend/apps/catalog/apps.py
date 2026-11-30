from django.apps import AppConfig


class CatalogConfig(AppConfig):
    name = "apps.catalog"
    label = "catalog"

    def ready(self):
        from django.core import checks

        checks.register(check_printer_code_key)


def check_printer_code_key(app_configs=None, **kwargs):
    """A PRINTER_CODE_KEY that is not a Fernet key would make every access code save fail."""
    from django.conf import settings
    from django.core.checks import Error

    key = getattr(settings, "PRINTER_CODE_KEY", "")
    if not key:
        return []
    from cryptography.fernet import Fernet

    try:
        Fernet(key.encode() if isinstance(key, str) else key)
    except (ValueError, TypeError):
        return [Error("PRINTER_CODE_KEY is not a valid Fernet key.",
                      hint='Make one with: python -c "from cryptography.fernet import Fernet; '
                           'print(Fernet.generate_key().decode())"', id="catalog.E001")]
    return []

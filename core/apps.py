from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "core"

    def ready(self):
        # Registers the go-live checks shown by `python manage.py check --deploy`.
        from core import checks  # noqa: F401

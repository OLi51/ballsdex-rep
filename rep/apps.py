from django.apps import AppConfig


class RepConfig(AppConfig):
    name = "rep"
    dpy_package = "rep.ext"

    def ready(self):
        from . import signals  # noqa: F401

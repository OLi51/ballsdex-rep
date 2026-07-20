from django.core.validators import RegexValidator
from django.db import models

from bd_models.models import Player

DISCORD_WEBHOOK_RE = RegexValidator(
    r"^https://discord.com/api/webhooks/[0-9]{17,22}/[a-zA-Z0-9-_]{68}$",
    message="Only Discord webhooks are supported.",
)


class Reputation(models.Model):
    player = models.OneToOneField(Player, on_delete=models.CASCADE, related_name="reputation")
    score = models.IntegerField(default=200, help_text="Current reputation score")

    class Meta:
        db_table = "rep_reputation"

    def __str__(self) -> str:
        return f"{self.player} ({self.score})"


class RepSettings(models.Model):
    """
    Singleton configuration for the reputation package, editable from the admin panel
    instead of being hardcoded in the source.
    """

    log_webhook = models.URLField(
        help_text="Discord webhook URL where reputation changes are logged. Leave empty to disable logging.",
        validators=(DISCORD_WEBHOOK_RE,),
        null=True,
        blank=True,
        default=None,
    )

    class Meta:
        db_table = "rep_config"
        verbose_name_plural = "Rep settings"

    def __str__(self) -> str:
        return "Reputation package settings"

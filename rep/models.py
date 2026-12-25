from datetime import datetime, timedelta

from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.db.models.functions import Cast, NullIf
from django.utils import timezone

from bd_models.models import Player

from .names import NAME_MAX, name_key, tidy_name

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


STARTING_SCORE: int = Reputation._meta.get_field("score").default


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


class PartyQuerySet(models.QuerySet["Party"]):
    def scored(self):
        """
        Add each party's `size`, and its `score`: how far its members' ratings are from the starting
        score, added up, or None if none of them has been rated. Counting whole ratings would give a
        party the starting score for every member who was rated even once. A rating below the start
        takes away: `/rep remove` pays whoever uses it, so if it cost the party nothing, members
        could take from each other for free points.
        """
        rating = "members__player__reputation__score"
        # Widened first: the lowest rating there can be, minus the starting score, no longer fits the
        # column's 32 bits. A row that is at the starting score counts as unrated, as it does for the
        # player leaderboard.
        moved = Cast(NullIf(rating, models.Value(STARTING_SCORE)), models.BigIntegerField()) - STARTING_SCORE
        return self.annotate(size=models.Count("members"), score=models.Sum(moved))


class Party(models.Model):
    """
    A group of players. It has at least one member: see `signals` for what happens to the last one.
    """

    name = models.CharField(max_length=NAME_MAX, help_text="What players see, and find the party by")
    # The name as it is compared: longer, because some letters become three when case is ignored.
    key = models.CharField(max_length=NAME_MAX * 3, unique=True, editable=False)
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    objects = PartyQuerySet.as_manager()

    class Meta:
        db_table = "rep_party"
        verbose_name_plural = "parties"

    def __str__(self) -> str:
        return self.name

    def clean(self):
        try:
            self.name = tidy_name(self.name)
        except ValueError as refusal:
            raise ValidationError({"name": str(refusal)}) from None
        if Party.objects.filter(key=name_key(self.name)).exclude(pk=self.pk).exists():
            raise ValidationError({"name": "There already is a party with that name."})

    def save(self, *args, **kwargs):
        self.key = name_key(self.name)
        super().save(*args, **kwargs)


class PartyMember(models.Model):
    """
    A party's first member, in the order below, is its leader. So there always is one: when the
    leader goes, whoever has been in the party longest is first.
    """

    party = models.ForeignKey(Party, on_delete=models.CASCADE, related_name="members")
    # one to one, so nobody can be in two parties
    player = models.OneToOneField(Player, on_delete=models.CASCADE, related_name="party_member")
    appointed = models.BooleanField(
        default=False, help_text="Was handed the leadership, and leads ahead of those who joined earlier"
    )
    joined_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "rep_party_member"
        ordering = ("-appointed", "joined_at", "pk")
        constraints = (
            models.UniqueConstraint(
                fields=("party",), condition=models.Q(appointed=True), name="rep_party_one_appointed"
            ),
        )

    def __str__(self) -> str:
        return str(self.player)


class PartyInvite(models.Model):
    """
    An invite, and for as long as it could have lasted, the memory of one: that keeps a player from
    being asked over and over. It has no party any more if it was taken back or the party is gone.
    """

    LIFETIME = timedelta(hours=24)

    party = models.ForeignKey(Party, on_delete=models.SET_NULL, null=True, related_name="invites")
    player = models.ForeignKey(Player, on_delete=models.CASCADE, related_name="party_invites")
    invited_by = models.ForeignKey(Player, on_delete=models.CASCADE, related_name="+")
    sent_at = models.DateTimeField(default=timezone.now)
    declined = models.BooleanField(default=False)

    class Meta:
        db_table = "rep_party_invite"
        constraints = (models.UniqueConstraint(fields=("party", "player"), name="rep_party_one_invite"),)

    def __str__(self) -> str:
        return f"{self.player} to {self.party}"

    @property
    def expires_at(self) -> datetime:
        return self.sent_at + self.LIFETIME

    @property
    def is_open(self) -> bool:
        return self.party_id is not None and not self.declined and self.expires_at > timezone.now()

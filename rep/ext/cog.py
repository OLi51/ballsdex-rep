import logging
import math
import random
from typing import TYPE_CHECKING, Literal

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands
from django.db.models import F

from ballsdex.core.utils.checks import app_check, is_staff
from bd_models.models import Player as PlayerModel

from ..models import STARTING_SCORE, Party, RepSettings
from ..models import Reputation as ReputationModel
from .party import PartyCommands

if TYPE_CHECKING:
    from ballsdex.core.bot import BallsDexBot

log = logging.getLogger("ballsdex.packages.rep")

RANKS = {
    "disgustingly awful...": -2000,
    "shiveringly awful..": -1200,
    "awful.": -500,
    "terrible": -250,
    "Bad standing": -50,
    "Not great": 150,
    "Even": 201,
    "Could be worse": 500,
    "Mediocre": 800,
    "Could be better": 1200,
    "Pretty good": 2750,
    "Nice": 5000,
    "Excellent": 7500,
    "Impressive": 12500,
    "Very High": 20000,
    "Wondrous": 35000,
    "Stupendous!": 60000,
    "Fascinating!!": 80000,
    "Unimaginable!!!": 120000,
}


def get_rank(score: int) -> str:
    for label, threshold in sorted(RANKS.items(), key=lambda x: x[1]):
        if score <= threshold:
            return label
    return "SHATTERINGLY PHENOMENAL!"


# As far from zero as staff may put a score. The column is a 32-bit integer (2,147,483,647), and
# this leaves room above it, so players can still rate somebody who was put at the limit.
SCORE_LIMIT = 2_000_000_000


def apply_operation(score: int, op: str, amount: float) -> int:
    """
    The score after a staff operation. Raises ValueError, with a message for staff, if there is none.
    """
    too_far = f"That would put the score past {SCORE_LIMIT:,}, further than a score can go."
    if not math.isfinite(amount):
        raise ValueError("That isn't a number a score can use.")

    try:
        if op == "set":
            result = amount
        elif op == "multiply":
            result = score * amount
        elif op == "exponentiate":
            result = score**amount
        else:
            result = score + amount
    except OverflowError:
        raise ValueError(too_far) from None
    except ZeroDivisionError:
        raise ValueError("Zero can't be raised to a negative power.") from None

    if isinstance(result, complex):
        # a negative score raised to a non-integer exponent has no real result
        raise ValueError(
            "That exponent produces a non-real result on a negative score. "
            "Use an integer amount, or `set`/`add` this negative score positive first."
        )
    if abs(result) > SCORE_LIMIT:
        raise ValueError(too_far)
    return int(result)


class Reputation(PartyCommands, commands.GroupCog, group_name="rep"):
    """
    Give reputation points to other players.
    """

    def __init__(self, bot: "BallsDexBot"):
        self.bot = bot

    async def _get_rep(self, discord_id: int) -> ReputationModel:
        player, _ = await PlayerModel.objects.aget_or_create(discord_id=discord_id)
        rep, _ = await ReputationModel.objects.aget_or_create(player=player)
        return rep

    async def _refused(self, interaction: discord.Interaction, target: discord.Member) -> bool:
        """
        Whether this player may not rate the target, having told them so.

        Members of one party can't rate each other: `/rep add` pays both sides, so they could raise
        their party's score between them for as long as they liked.
        """
        if target == interaction.user or target.bot:
            why = "You can't do that."
        elif (
            await Party.objects.filter(members__player__discord_id=interaction.user.id)
            .filter(members__player__discord_id=target.id)
            .aexists()
        ):
            why = "You can't do that: you two are in the same party."
        else:
            return False
        await interaction.response.send_message(why, ephemeral=True)
        return True

    async def _log(self, content: str | None = None, embed: discord.Embed | None = None):
        """
        Log to the webhook, if one is set. Call it after replying: the score has already moved, so
        a slow or broken webhook must neither delay the reply nor make the command look failed.
        """
        try:
            config = await RepSettings.objects.afirst()
            if not config or not config.log_webhook:
                return
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
                webhook = discord.Webhook.from_url(config.log_webhook, session=session)
                await webhook.send(content=content, embed=embed)
        except Exception:
            log.exception("Failed to send rep log webhook")

    @app_commands.command(name="check")
    @app_commands.checks.cooldown(1, 6, key=lambda i: i.user.id)
    async def points_show(
        self,
        interaction: discord.Interaction,
        user: discord.User | None = None,
    ):
        """
        Check your, or others' rep.
        """
        user_obj = user or interaction.user
        await interaction.response.defer(thinking=True)
        # Only looks: creating a row here would put everyone who was ever checked on the leaderboard.
        rep = await ReputationModel.objects.filter(player__discord_id=user_obj.id).afirst()
        score = rep.score if rep else STARTING_SCORE
        rank = get_rank(score)

        if user_obj == interaction.user:
            await interaction.followup.send(f"You have {score} Reputation. ({rank})")
        else:
            await interaction.followup.send(f"{user_obj.name} has {score} Reputation. ({rank})")

    @app_commands.command(name="lcheck")
    @app_commands.checks.cooldown(1, 180, key=lambda i: i.user.id)
    async def leader_show(
        self,
        interaction: discord.Interaction,
    ):
        """
        Check the reputation leaderboard.
        """
        await interaction.response.defer(thinking=True)
        # /rep check used to store the starting score for whoever was looked up. Those rows say
        # nothing about anyone, so they stay off the board.
        rated = ReputationModel.objects.exclude(score=STARTING_SCORE)
        top = [rep async for rep in rated.select_related("player").order_by("-score")[:10]]
        if not top:
            await interaction.followup.send("Nobody has any reputation yet.")
            return

        lines = []
        for i, rep in enumerate(top, start=1):
            lines.append(f"**{i}.** <@{rep.player.discord_id}> — {rep.score} ({get_rank(rep.score)})")

        embed = discord.Embed(
            title="Reputation leaderboard",
            description="\n".join(lines),
            color=discord.Color.blurple(),
        )
        await interaction.followup.send(embed=embed)

    @app_commands.command(name="add")
    @app_commands.checks.cooldown(1, 300, key=lambda i: i.user.id)
    async def points_add(
        self,
        interaction: discord.Interaction,
        target: discord.Member,
        amount: app_commands.Range[int, 1, 5] = 3,
    ):
        """
        Add to Someone's Reputation

        Parameters
        ----------
        amount: int
            Amount to Add to rep.
        target: str
            Who to do it to?
        """
        if await self._refused(interaction, target):
            return

        rep = await self._get_rep(target.id)
        sender_rep = await self._get_rep(interaction.user.id)

        rs = random.randint(2, 10)
        target_delta = amount * 20 - rs
        sender_delta = int(amount * 6 + rs / 2)

        # Atomic F()-based updates: two concurrent commands touching the same row can never
        # clobber each other's delta, unlike a Python-side read-modify-write + save().
        await ReputationModel.objects.filter(pk=rep.pk).aupdate(score=F("score") + target_delta)
        await ReputationModel.objects.filter(pk=sender_rep.pk).aupdate(score=F("score") + sender_delta)
        rep = await ReputationModel.objects.aget(pk=rep.pk)

        rank = get_rank(rep.score)
        await interaction.response.send_message(f"<@{target.id}> now has {rep.score} Reputation. ({rank})")

        await self._log(
            f"<@{interaction.user.id}>/{interaction.user.id} added {amount} to "
            f"<@{target.id}>/{target.id}'s rep"
        )

    @app_commands.command(name="remove")
    @app_commands.checks.cooldown(1, 240, key=lambda i: i.user.id)
    async def points_rem(
        self,
        interaction: discord.Interaction,
        target: discord.Member,
        amount: app_commands.Range[int, 1, 5] = 3,
    ):
        """
        Remove from Someone's Reputation

        Parameters
        ----------
        amount: int
            Amount to Remove from rep.
        target: str
            Who to do it to?
        """
        if await self._refused(interaction, target):
            return

        rep = await self._get_rep(target.id)
        sender_rep = await self._get_rep(interaction.user.id)

        rs = random.randint(2, 10)
        target_delta = -amount * 20 + rs
        sender_delta = int(amount * 6 - rs / 2)

        # Atomic F()-based updates: see points_add for why this isn't a Python-side +=/save().
        await ReputationModel.objects.filter(pk=rep.pk).aupdate(score=F("score") + target_delta)
        await ReputationModel.objects.filter(pk=sender_rep.pk).aupdate(score=F("score") + sender_delta)
        rep = await ReputationModel.objects.aget(pk=rep.pk)

        rank = get_rank(rep.score)
        await interaction.response.send_message(f"<@{target.id}> now has {rep.score} Reputation. ({rank})")

        await self._log(
            f"<@{interaction.user.id}>/{interaction.user.id} removed {amount} from "
            f"<@{target.id}>/{target.id}'s rep"
        )

    @app_commands.command(name="increment")
    @app_check(is_staff())
    async def points_increment(
        self,
        interaction: discord.Interaction,
        amount: float,
        target: discord.User,
        op: Literal["add", "set", "multiply", "exponentiate"] = "add",
    ):
        """
        Staff-only: directly adjust someone's reputation.

        Parameters
        ----------
        amount: float
            Amount to apply with the chosen operation.
        target: discord.User
            Who to apply this to.
        op: str
            How to apply the amount.
        """
        rep = await self._get_rep(target.id)

        # Write only if the score is still the one this was worked out from, and start over if it
        # isn't: a player's rating that lands in between is kept instead of overwritten.
        while True:
            before = rep.score
            try:
                after = apply_operation(before, op, amount)
            except ValueError as refusal:
                await interaction.response.send_message(str(refusal), ephemeral=True)
                return
            if await ReputationModel.objects.filter(pk=rep.pk, score=before).aupdate(score=after):
                break
            rep = await ReputationModel.objects.aget(pk=rep.pk)

        rank = get_rank(after)
        await interaction.response.send_message(f"<@{target.id}> now has {after} Reputation. ({rank})")

        embed = discord.Embed(
            title="Rep Change",
            description=f"<@{interaction.user.id}> updated <@{target.id}>'s rep",
            color=discord.Color.red(),
        )
        embed.add_field(name="Operation", value=op, inline=True)
        embed.add_field(name="Amount", value=amount, inline=True)
        embed.add_field(name="Before", value=before, inline=True)
        embed.add_field(name="After", value=after, inline=True)

        await self._log(embed=embed)

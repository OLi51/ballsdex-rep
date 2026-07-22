import logging
import random
from typing import TYPE_CHECKING, Literal

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands
from django.db.models import F

from ballsdex.core.utils.checks import app_check, is_staff
from bd_models.models import Player as PlayerModel

from ..models import RepSettings
from ..models import Reputation as ReputationModel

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


class Reputation(commands.GroupCog, group_name="rep"):
    """
    Give reputation points to other players.
    """

    def __init__(self, bot: "BallsDexBot"):
        self.bot = bot

    async def _get_rep(self, discord_id: int) -> ReputationModel:
        player, _ = await PlayerModel.objects.aget_or_create(discord_id=discord_id)
        rep, _ = await ReputationModel.objects.aget_or_create(player=player)
        return rep

    async def _log(self, content: str | None = None, embed: discord.Embed | None = None):
        config = await RepSettings.objects.afirst()
        if not config or not config.log_webhook:
            return
        try:
            async with aiohttp.ClientSession() as session:
                webhook = discord.Webhook.from_url(config.log_webhook, session=session)
                await webhook.send(content=content, embed=embed)
        except discord.HTTPException as e:
            log.error(f"Failed to send rep log webhook: {e}")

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
        rep = await self._get_rep(user_obj.id)
        rank = get_rank(rep.score)

        if user_obj == interaction.user:
            await interaction.followup.send(f"You have {rep.score} Reputation. ({rank})")
        else:
            await interaction.followup.send(f"{user_obj.name} has {rep.score} Reputation. ({rank})")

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
        top = [rep async for rep in ReputationModel.objects.select_related("player").order_by("-score")[:10]]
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
        if target == interaction.user or target.bot:
            await interaction.response.send_message("You can't do that.", ephemeral=True)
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

        await self._log(
            f"<@{interaction.user.id}>/{interaction.user.id} added {amount} to "
            f"<@{target.id}>/{target.id}'s rep"
        )

        rank = get_rank(rep.score)
        await interaction.response.send_message(f"<@{target.id}> now has {rep.score} Reputation. ({rank})")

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
        if target == interaction.user or target.bot:
            await interaction.response.send_message("You can't do that.", ephemeral=True)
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

        await self._log(
            f"<@{interaction.user.id}>/{interaction.user.id} removed {amount} from "
            f"<@{target.id}>/{target.id}'s rep"
        )

        rank = get_rank(rep.score)
        await interaction.response.send_message(f"<@{target.id}> now has {rep.score} Reputation. ({rank})")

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
        before = rep.score

        if op == "set":
            rep.score = int(amount)
        elif op == "multiply":
            rep.score = int(rep.score * amount)
        elif op == "exponentiate":
            result = rep.score**amount
            if isinstance(result, complex):
                # a negative score raised to a non-integer exponent has no real result
                await interaction.response.send_message(
                    "That exponent produces a non-real result on a negative score. "
                    "Use an integer amount, or `set`/`add` this negative score positive first.",
                    ephemeral=True,
                )
                return
            rep.score = int(result)
        else:
            rep.score = int(rep.score + amount)

        await rep.asave(update_fields=("score",))

        embed = discord.Embed(
            title="Rep Change",
            description=f"<@{interaction.user.id}> updated <@{target.id}>'s rep",
            color=discord.Color.red(),
        )
        embed.add_field(name="Operation", value=op, inline=True)
        embed.add_field(name="Amount", value=amount, inline=True)
        embed.add_field(name="Before", value=before, inline=True)
        embed.add_field(name="After", value=rep.score, inline=True)

        await self._log(embed=embed)

        rank = get_rank(rep.score)
        await interaction.response.send_message(f"<@{target.id}> now has {rep.score} Reputation. ({rank})")

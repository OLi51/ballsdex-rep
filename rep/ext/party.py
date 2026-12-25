import re
from typing import TYPE_CHECKING, Any, Callable

import discord
from discord import app_commands
from django.db.models import Count, F
from django.utils import timezone

from ballsdex.core.discord import View
from ballsdex.core.utils.buttons import ConfirmChoiceView
from ballsdex.core.utils.utils import can_mention

from .. import parties
from ..models import STARTING_SCORE, Party, PartyInvite, PartyMember
from ..names import NAME_MAX, NAME_MIN, isolated, name_key

if TYPE_CHECKING:
    from ballsdex.core.bot import BallsDexBot

# For messages that name players without being addressed to them
QUIET = discord.AllowedMentions.none()


def bold(party: Party) -> str:
    return f"**{isolated(party.name)}**"


async def open_invites(discord_id: int) -> tuple[str, View]:
    """
    The invites a player can still answer, and the buttons to do it with.
    """
    invites = PartyInvite.objects.filter(
        player__discord_id=discord_id,
        party__isnull=False,
        declined=False,
        sent_at__gt=timezone.now() - PartyInvite.LIFETIME,
    )
    invites = invites.select_related("party", "invited_by").annotate(size=Count("party__members")).order_by("sent_at")
    lines, view = [], View(timeout=None)
    # Four buttons fit in a row, so this many invites fit in a message.
    async for invite in invites[: parties.MAX_INVITES]:
        lines.append(
            f"{bold(invite.party)}, a party of {invite.size}, from <@{invite.invited_by.discord_id}>. "
            f"Ends {discord.utils.format_dt(invite.expires_at, 'R')}."
        )
        row = (len(lines) - 1) // 2
        view.add_item(InviteButton(invite.pk, "accept", f"Join {invite.party}", row))
        view.add_item(InviteButton(invite.pk, "decline", f"Decline {invite.party}", row))
    return "\n".join(lines) or "You have no open invites.", view


class InviteButton(
    discord.ui.DynamicItem[discord.ui.Button], template=r"rep:invite:(?P<invite>[0-9]+):(?P<answer>accept|decline)"
):
    """
    Accepts or declines an invite. All it needs to know is in its ID, so it works after a restart.
    """

    def __init__(self, invite_id: int, answer: str, label: str | None = None, row: int | None = None):
        style = discord.ButtonStyle.success if answer == "accept" else discord.ButtonStyle.secondary
        custom_id = f"rep:invite:{invite_id}:{answer}"
        super().__init__(
            discord.ui.Button(label=label or answer.capitalize(), style=style, custom_id=custom_id, row=row)
        )
        self.invite_id = invite_id
        self.answer = answer

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Item, match: re.Match[str]):
        return cls(int(match["invite"]), match["answer"])

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        # What Ballsdex checks for its own buttons, the blacklist among it. This one isn't in one
        # of its views by the time it's pressed.
        return await View().interaction_check(interaction)

    async def callback(self, interaction: discord.Interaction):
        try:
            if self.answer == "accept":
                party = await parties.attempt(parties.accept, interaction.user.id, self.invite_id)
                result = f"<@{interaction.user.id}> joined {bold(party)}."
            else:
                party = await parties.attempt(parties.decline, interaction.user.id, self.invite_id)
                result = f"<@{interaction.user.id}> declined the invite to {bold(party)}."
        except parties.InviteGone as refusal:
            result = str(refusal)
        except parties.Refused as refusal:
            await interaction.response.send_message(str(refusal), ephemeral=True, allowed_mentions=QUIET)
            return

        view = None
        if interaction.message and interaction.message.flags.ephemeral:
            # this is the list from /rep party join, which may have others in it
            others, view = await open_invites(interaction.user.id)
            result = f"{result}\n\n{others}"
        await interaction.response.edit_message(content=result, view=view, allowed_mentions=QUIET)


class PartyCommands:
    """
    The `/rep party` commands, as a part of the reputation cog.
    """

    bot: "BallsDexBot"
    _log: Callable

    party = app_commands.Group(name="party", description="Team up with other players.")

    async def cog_load(self):
        self.bot.add_dynamic_items(InviteButton)

    async def cog_unload(self):
        self.bot.remove_dynamic_items(InviteButton)

    async def _change(self, interaction: discord.Interaction, change: Callable, *args) -> Any:
        """
        Make a change to a party. If it's refused, tell the player why, and return None.
        """
        try:
            return await parties.attempt(change, *args)
        except parties.Refused as refusal:
            send = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
            await send(str(refusal), ephemeral=True, allowed_mentions=QUIET)

    async def _log_party(self, interaction: discord.Interaction, party: Party, event: str):
        """
        Parties starting and ending are logged, so staff see the names players come up with.
        """
        user = interaction.user.id
        await self._log(
            embed=discord.Embed(
                title=f"Party {event}", description=f"{bold(party)}, by <@{user}>/{user}", color=discord.Color.blurple()
            )
        )

    @party.command(name="create")
    @app_commands.checks.cooldown(2, 60, key=lambda i: i.user.id)
    async def party_create(self, interaction: discord.Interaction, name: app_commands.Range[str, NAME_MIN, NAME_MAX]):
        """
        Found a party of your own, and lead it.

        Parameters
        ----------
        name: str
            Letters, numbers, spaces and ' - ! ? &
        """
        party = await self._change(interaction, parties.create, interaction.user.id, name)
        if not party:
            return
        await interaction.response.send_message(
            f"<@{interaction.user.id}> founded {bold(party)}. Invite others with `/rep party invite`.",
            allowed_mentions=QUIET,
        )
        await self._log_party(interaction, party, "created")

    @party.command(name="invite")
    @app_commands.checks.cooldown(1, 20, key=lambda i: i.user.id)
    async def party_invite(self, interaction: discord.Interaction, user: discord.Member):
        """
        Invite someone to the party you lead.

        Parameters
        ----------
        user: discord.Member
            Who to invite. They have a day to answer.
        """
        if user == interaction.user or user.bot:
            await interaction.response.send_message("You can't do that.", ephemeral=True)
            return
        if user.id in self.bot.blacklist:
            await interaction.response.send_message("You cannot invite a blacklisted user.", ephemeral=True)
            return
        invited = await self._change(interaction, parties.invite, interaction.user.id, user.id)
        if not invited:
            return

        party, invite, size = invited
        view = View(timeout=None)
        view.add_item(InviteButton(invite.pk, "accept"))
        view.add_item(InviteButton(invite.pk, "decline"))
        await interaction.response.send_message(
            f"<@{user.id}>, <@{interaction.user.id}> invites you to {bold(party)}, a party of {size}. "
            f"You can answer until {discord.utils.format_dt(invite.expires_at, 'f')}, here or with `/rep party join`.",
            view=view,
            allowed_mentions=await can_mention([invite.player]),
        )

    @party.command(name="join")
    @app_commands.checks.cooldown(1, 6, key=lambda i: i.user.id)
    async def party_join(self, interaction: discord.Interaction):
        """
        See the invites you have, and accept or decline them.
        """
        content, view = await open_invites(interaction.user.id)
        await interaction.response.send_message(content, view=view, ephemeral=True, allowed_mentions=QUIET)

    @party.command(name="leave")
    @app_commands.checks.cooldown(1, 6, key=lambda i: i.user.id)
    async def party_leave(self, interaction: discord.Interaction):
        """
        Leave your party. If you lead it, whoever has been in it longest takes over.
        """
        left = await self._change(interaction, parties.leave, interaction.user.id)
        if not left:
            return
        party, leader, led = left
        message = f"<@{interaction.user.id}> left {bold(party)}."
        if not leader:
            message += " That was its last member, so the party is no more."
        elif led:
            message += f" <@{leader.player.discord_id}> leads it now."
        await interaction.response.send_message(message, allowed_mentions=QUIET)
        if not leader:
            await self._log_party(interaction, party, "ended")

    @party.command(name="remove")
    @app_commands.checks.cooldown(1, 6, key=lambda i: i.user.id)
    async def party_remove(self, interaction: discord.Interaction, user: discord.User):
        """
        Remove someone from the party you lead, or take back their invite.

        Parameters
        ----------
        user: discord.User
            The member to remove, or the player you invited.
        """
        removed = await self._change(interaction, parties.remove, interaction.user.id, user.id)
        if not removed:
            return
        party, was_member = removed
        if was_member:
            message = f"<@{interaction.user.id}> removed <@{user.id}> from {bold(party)}."
        else:
            message = f"<@{user.id}>'s invite to {bold(party)} is taken back."
        await interaction.response.send_message(message, ephemeral=not was_member, allowed_mentions=QUIET)

    @party.command(name="transfer")
    @app_commands.checks.cooldown(1, 6, key=lambda i: i.user.id)
    async def party_transfer(self, interaction: discord.Interaction, user: discord.User):
        """
        Hand the party you lead over to another member.

        Parameters
        ----------
        user: discord.User
            The member who will lead it.
        """
        party = await self._change(interaction, parties.transfer, interaction.user.id, user.id)
        if not party:
            return
        await interaction.response.send_message(
            f"<@{interaction.user.id}> handed {bold(party)} over to <@{user.id}>.", allowed_mentions=QUIET
        )

    @party.command(name="disband")
    @app_commands.checks.cooldown(1, 6, key=lambda i: i.user.id)
    async def party_disband(self, interaction: discord.Interaction):
        """
        End the party you lead, for all of its members.
        """
        led = await self._change(interaction, parties.led_party, interaction.user.id)
        if not led:
            return
        party, size = led
        view = ConfirmChoiceView(interaction, accept_message="Disbanding...", cancel_message="The party stays.")
        await interaction.response.send_message(
            f"Disband {bold(party)}? It has {size} member{'' if size == 1 else 's'}, and this can't be undone.",
            view=view,
            ephemeral=True,
        )
        await view.wait()
        if not view.value or not await self._change(interaction, parties.disband, interaction.user.id, party.pk):
            return
        await interaction.followup.send(
            f"<@{interaction.user.id}> disbanded {bold(party)}.", ephemeral=False, allowed_mentions=QUIET
        )
        await self._log_party(interaction, party, "ended")

    @party.command(name="show")
    @app_commands.checks.cooldown(1, 6, key=lambda i: i.user.id)
    async def party_show(self, interaction: discord.Interaction, name: str | None = None):
        """
        Show your party, or another one.

        Parameters
        ----------
        name: str
            The party to show. Leave it out for your own.
        """
        if name:
            wanted = Party.objects.filter(key=name_key(name))
            missing = "There's no party with that name."
        else:
            wanted = Party.objects.filter(
                pk__in=PartyMember.objects.filter(player__discord_id=interaction.user.id).values("party")
            )
            missing = (
                "You aren't in a party. Found one with `/rep party create`, or see your invites with `/rep party join`."
            )
        party = await wanted.scored().afirst()
        members = PartyMember.objects.filter(party=party).annotate(
            discord_id=F("player__discord_id"), rating=F("player__reputation__score")
        )

        lines = []
        async for member in members:
            rating = member.rating
            if rating is None or rating == STARTING_SCORE:
                rating = "not rated yet"
            elif rating > STARTING_SCORE:
                rating = f"{rating} (+{rating - STARTING_SCORE})"  # what it adds to the party's score
            crown = "" if lines else "\N{CROWN} "
            lines.append(f"{crown}<@{member.discord_id}> — {rating}")
        if not party or not lines:
            await interaction.response.send_message(missing, ephemeral=True)
            return

        embed = discord.Embed(title=isolated(party.name), description="\n".join(lines), color=discord.Color.blurple())
        embed.add_field(name="Score", value=party.score or 0)
        embed.add_field(name="Members", value=f"{len(lines)} of {parties.PARTY_SIZE}")
        embed.add_field(name="Founded", value=discord.utils.format_dt(party.created_at, "D"))
        await interaction.response.send_message(embed=embed)

    @party_show.autocomplete("name")
    async def party_names(self, interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        found = Party.objects.filter(key__contains=name_key(current)).order_by("key")[:25]
        return [app_commands.Choice(name=party.name, value=party.name) async for party in found]

    @party.command(name="leaderboard")
    @app_commands.checks.cooldown(1, 180, key=lambda i: i.user.id)
    async def party_leaderboard(self, interaction: discord.Interaction):
        """
        Check the party leaderboard.
        """
        await interaction.response.defer(thinking=True)
        # The older party goes first when two are level.
        rated = Party.objects.scored().filter(score__isnull=False).order_by("-score", "created_at", "pk")
        lines = []
        async for party in rated[:10]:
            size = f"{party.size} member{'' if party.size == 1 else 's'}"
            lines.append(f"**{len(lines) + 1}.** {isolated(party.name)} — {party.score} ({size})")
        if not lines:
            await interaction.followup.send("No party has any reputation yet.")
            return

        embed = discord.Embed(title="Party leaderboard", description="\n".join(lines), color=discord.Color.blurple())
        await interaction.followup.send(embed=embed)

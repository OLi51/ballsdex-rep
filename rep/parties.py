"""
Everything that changes a party. These are plain functions, because Django has no transactions for
async code: the commands call them through `attempt`.

Each one locks the party's row before it looks at who is in it, so two of them never work on the
same party at once. That is what holds a party to its size. That nobody is in two parties, and that
no two parties share a name, is up to the database.
"""

from datetime import timedelta
from typing import Callable

from asgiref.sync import sync_to_async
from discord.utils import format_dt
from django.db import IntegrityError, transaction
from django.utils import timezone

from bd_models.models import Block, Player

from .models import Party, PartyInvite, PartyMember
from .names import name_key, tidy_name

PARTY_SIZE = 8

# What one player can be sent, by everybody together, in the time an invite lasts
MAX_INVITES = 10
# How soon the same leader can invite the same player again. After a no, it's an invite's lifetime.
INVITE_AGAIN = timedelta(minutes=15)


class Refused(Exception):
    """
    Why something wasn't done, in words for the player who asked for it.
    """


class InviteGone(Refused):
    """
    An invite nobody can answer any more.
    """

    def __init__(self):
        super().__init__("That invite isn't open any more.")


async def attempt[T](change: Callable[..., T], *args) -> T:
    """
    Make one of the changes below. If somebody else gets to the same name or player first, the
    database refuses ours. They are done by then, so a second try sees it and says what's wrong.
    """
    try:
        return await sync_to_async(change)(*args)
    except IntegrityError:
        pass
    try:
        return await sync_to_async(change)(*args)
    except IntegrityError:
        raise Refused("Something else changed at that very moment. Please try again.") from None


def _lock(party_id: int | None) -> tuple[Party | None, list[PartyMember]]:
    """
    A party, held until the transaction ends, and its members, the leader first.
    """
    party = Party.objects.select_for_update().filter(pk=party_id).first()
    return party, list(party.members.select_related("player")) if party else []


def _own_party(discord_id: int, *, leading: bool = False) -> tuple[Party, list[PartyMember], PartyMember]:
    """
    The locked party a player is in, its members, and which of them they are.
    """
    membership = PartyMember.objects.filter(player__discord_id=discord_id).first()
    party, members = _lock(membership.party_id if membership else None)
    # Looked up again, as they may have gone while this waited for the lock.
    me = next((member for member in members if member.player.discord_id == discord_id), None)
    if not party or not me:
        raise Refused("You aren't in a party.")
    if leading and me != members[0]:
        raise Refused("Only the party's leader can do that.")
    return party, members, me


def _own_invite(discord_id: int, invite_id: int) -> tuple[Party, list[PartyMember], PartyInvite]:
    """
    The locked party an open invite is from, its members, and the invite.
    """
    invites = PartyInvite.objects.select_related("player").filter(pk=invite_id)
    invite = invites.first()
    if invite and invite.player.discord_id != discord_id:
        raise Refused("This invite isn't for you.")
    party, members = _lock(invite.party_id if invite else None)
    # Looked up again, as it may have been answered or taken back while this waited for the lock.
    invite = invites.first()
    if not party or not invite or not invite.is_open:
        raise InviteGone
    return party, members, invite


def _blocked(player: Player, other: Player) -> bool:
    return Block.objects.filter(player1=player, player2=other).exists()


@transaction.atomic
def create(discord_id: int, name: str) -> Party:
    try:
        name = tidy_name(name)
    except ValueError as refusal:
        raise Refused(str(refusal)) from None
    player, _ = Player.objects.get_or_create(discord_id=discord_id)
    if PartyMember.objects.filter(player=player).exists():
        raise Refused("You're already in a party. Leave it first, with `/rep party leave`.")
    if Party.objects.filter(key=name_key(name)).exists():
        raise Refused("There already is a party with that name.")
    party = Party.objects.create(name=name)
    PartyMember.objects.create(party=party, player=player)
    return party


@transaction.atomic
def invite(discord_id: int, target_id: int) -> tuple[Party, PartyInvite, int]:
    """
    Invite a player to the party somebody leads. Returns the size of the party along with it.
    """
    party, members, me = _own_party(discord_id, leading=True)
    if any(member.player.discord_id == target_id for member in members):
        raise Refused("They're already in your party.")
    if len(members) >= PARTY_SIZE:
        raise Refused(f"Your party is full: it has {PARTY_SIZE} members.")

    target, _ = Player.objects.get_or_create(discord_id=target_id)
    if _blocked(me.player, target):
        raise Refused("You have blocked this user. To unblock them, use `/player block remove`.")
    if _blocked(target, me.player):
        raise Refused("This user has blocked you, you cannot invite them.")
    if PartyMember.objects.filter(player=target).exists():
        raise Refused("They're already in a party.")

    now = timezone.now()
    PartyInvite.objects.filter(player=target, sent_at__lte=now - PartyInvite.LIFETIME).delete()
    past = list(PartyInvite.objects.filter(player=target))
    for one in past:
        from_party, from_me = one.party_id == party.pk, one.invited_by_id == me.player_id
        if from_party and one.is_open:
            raise Refused(f"They already have an open invite. It lasts until {format_dt(one.expires_at, 't')}.")
        if one.declined and (from_party or from_me):
            raise Refused(f"They declined an invite. You can ask again {format_dt(one.expires_at, 'R')}.")
        if from_me and one.sent_at + INVITE_AGAIN > now:
            raise Refused(f"You just invited them. You can ask again {format_dt(one.sent_at + INVITE_AGAIN, 'R')}.")
    if len(past) >= MAX_INVITES:
        raise Refused("They have been invited too often today. Try again tomorrow.")

    return party, PartyInvite.objects.create(party=party, player=target, invited_by=me.player), len(members)


@transaction.atomic
def accept(discord_id: int, invite_id: int) -> Party:
    party, members, invite = _own_invite(discord_id, invite_id)
    if PartyMember.objects.filter(player=invite.player).exists():
        raise Refused("You're already in a party. Leave it first, with `/rep party leave`.")
    if len(members) >= PARTY_SIZE:
        raise Refused(f"**{party}** is full: it has {PARTY_SIZE} members.")
    if _blocked(members[0].player, invite.player):
        raise InviteGone
    PartyMember.objects.create(party=party, player=invite.player)
    invite.delete()
    return party


@transaction.atomic
def decline(discord_id: int, invite_id: int) -> Party:
    party, _, invite = _own_invite(discord_id, invite_id)
    # Not `save`, which fails without the row: deleting the invited player takes it without the lock.
    party.invites.filter(pk=invite.pk).update(declined=True)
    return party


@transaction.atomic
def leave(discord_id: int) -> tuple[Party, PartyMember | None, bool]:
    """
    Returns the party, who leads it now, or None if that was its last member, and whether that's
    somebody new.
    """
    party, members, me = _own_party(discord_id)
    led = me == members[0]
    rest = [member for member in members if member != me]
    me.delete()  # the last one takes the party along: see `signals`
    return party, rest[0] if rest else None, led


@transaction.atomic
def remove(discord_id: int, target_id: int) -> tuple[Party, bool]:
    """
    Take a player out of the party somebody leads, or take back their invite to it. Returns the
    party, and whether they were a member.
    """
    party, members, me = _own_party(discord_id, leading=True)
    if target_id == discord_id:
        raise Refused("To leave the party yourself, use `/rep party leave`.")
    for member in members:
        if member.player.discord_id == target_id:
            member.delete()
            return party, True
    for invite in party.invites.filter(player__discord_id=target_id):
        if invite.is_open:
            party.invites.filter(pk=invite.pk).update(party=None)
            return party, False
    raise Refused("They aren't in your party, and have no open invite to it.")


@transaction.atomic
def transfer(discord_id: int, target_id: int) -> Party:
    party, members, me = _own_party(discord_id, leading=True)
    if target_id == discord_id:
        raise Refused("You already lead this party.")
    target = next((member for member in members if member.player.discord_id == target_id), None)
    if not target:
        raise Refused("They aren't in your party.")
    party.members.update(appointed=False)
    party.members.filter(pk=target.pk).update(appointed=True)
    return party


@transaction.atomic
def led_party(discord_id: int) -> tuple[Party, int]:
    """
    The party somebody leads, and its size, to ask them whether to end it.
    """
    party, members, _ = _own_party(discord_id, leading=True)
    return party, len(members)


@transaction.atomic
def disband(discord_id: int, party_id: int) -> Party:
    """
    End a party. It takes which one, as its leader may lead another by the time they confirm.
    """
    party, _, _ = _own_party(discord_id, leading=True)
    if party.pk != party_id:
        raise Refused("You aren't in that party any more.")
    party.delete()
    return party


@transaction.atomic
def delete_parties(party_ids: list[int]):
    """
    For staff. Locked first as well, so that nobody can join one that is halfway gone.
    """
    parties = Party.objects.filter(pk__in=party_ids)
    list(parties.order_by("pk").select_for_update())
    parties.delete()

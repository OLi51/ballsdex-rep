"""
Members don't only go by command: deleting a Ballsdex player, which players can do themselves, takes
their membership along. Whatever the way, the last member takes the party along.

Who leads needs nothing here, as that follows from who is left: see `PartyMember`.
"""

from django.db.models.signals import post_delete, pre_delete
from django.dispatch import receiver

from .models import Party, PartyMember


@receiver(pre_delete, sender=PartyMember)
def lock_party(instance: PartyMember, **kwargs):
    # Everything that changes who is in a party locks it first (see `parties`). Here it also keeps
    # the last two members, going at the same time, from each leaving it to the other.
    Party.objects.select_for_update().filter(pk=instance.party_id).first()


@receiver(post_delete, sender=PartyMember)
def close_empty_party(instance: PartyMember, origin, **kwargs):
    if getattr(origin, "model", type(origin)) is Party:
        return  # the party itself is being deleted, which is why the member is
    party = Party.objects.filter(pk=instance.party_id, members__isnull=True).first()
    if party:
        party.delete()

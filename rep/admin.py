from django.contrib import admin

from .models import Party, PartyMember, RepSettings, Reputation
from .parties import delete_parties


@admin.register(Reputation)
class ReputationAdmin(admin.ModelAdmin):
    list_display = ("player", "score")
    search_fields = ("player__discord_id",)
    autocomplete_fields = ("player",)


@admin.register(RepSettings)
class RepSettingsAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        # singleton: only allow adding if no instance exists yet
        return not RepSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


class PartyMemberInline(admin.TabularInline):
    """
    Who is in a party, the leader first. Only to look at: joining and leaving is up to the players.
    """

    model = PartyMember
    fields = readonly_fields = ("player", "joined_at")

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Party)
class PartyAdmin(admin.ModelAdmin):
    list_display = ("name", "created_at")
    search_fields = ("name", "members__player__discord_id")
    fields = ("name", "created_at")
    readonly_fields = ("created_at",)
    inlines = (PartyMemberInline,)

    def has_add_permission(self, request):
        return False  # a party starts with its first member, in Discord

    def delete_model(self, request, obj):
        delete_parties([obj.pk])

    def delete_queryset(self, request, queryset):
        delete_parties(list(queryset.values_list("pk", flat=True)))

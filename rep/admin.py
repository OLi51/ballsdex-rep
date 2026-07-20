from django.contrib import admin

from .models import RepSettings, Reputation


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

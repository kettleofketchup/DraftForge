from django.db.migrations.state import StateApps


def turn_off_in_running_seasons(apps: StateApps, keys: tuple[str, ...]) -> None:
    """Keep message types added by a later release off in seasons already running."""
    Season = apps.get_model("seasons", "Season")
    seasons = Season.objects.exclude(status="draft").only("pk", "notifications")
    for season in seasons.iterator():
        config = season.notifications
        if not isinstance(config, dict) or config.get("enabled") is not True:
            continue
        messages = config.get("messages", [])
        if not isinstance(messages, list):
            continue
        present = {m.get("key") for m in messages if isinstance(m, dict)}
        added = [{"key": key, "enabled": False} for key in keys if key not in present]
        if added:
            Season.objects.filter(pk=season.pk).update(
                notifications={**config, "messages": [*messages, *added]}
            )

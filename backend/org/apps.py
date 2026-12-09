from django.apps import AppConfig


class OrgConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "org"

    def ready(self) -> None:
        # App-registry startup wiring must wait until models are loaded.
        import org.mmr_requests.signals  # noqa: F401
        import org.signals  # noqa: F401
        from discordbot.signals import dm_outcome_recorded
        from org.api_connections.dm_delivery import on_dm_outcome

        dm_outcome_recorded.connect(
            on_dm_outcome, dispatch_uid="org.api_connections.dm_delivery"
        )

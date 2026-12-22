"""Discord bot's HTTP wrappers around the internal signup API, plus the Discord-state client.

The lower-level transport helpers (``post``, auth handling, generic GETs)
live in ``common.internal_client.transport`` because 30+ other worker/Celery call sites
share them. This package owns the bot-side signup-flow wrappers and
``discord_state`` (message-log leases, audit logs, Discord events/messages, sync state).
"""

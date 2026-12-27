- Grouped `discordbot`'s flat top-level modules into domain packages, with no change to URLs,
  payloads, auth, Celery task names or log event names. The structlog `logger` field changes for
  the modules that log under their own name:

  | Old logger | New logger |
  |---|---|
  | `discordbot.live_messages` | `discordbot.live.messages` |
  | `discordbot.live_worker` | `discordbot.live.worker` |
  | `discordbot.dm` | `discordbot.dm.send` |
  | `discordbot.dm_ledger` | `discordbot.dm.ledger` |
  | `discordbot.gateway_dm` | `discordbot.dm.gateway` |
  | `discordbot.activity` | `discordbot.activity.session` |
  | `discordbot.activity_auth` | `discordbot.activity.auth` |
  | `discordbot.activity_fake` | `discordbot.activity.fake` |
  | `discordbot.activity_intent` | `discordbot.activity.intent` |
  | `discordbot.activity_launch` | `discordbot.activity.launch` |
  | `discordbot.membership_feed` | `discordbot.membership.feed` |
  | `discordbot.membership_worker` | `discordbot.membership.worker` |
  | `discordbot.reaction_friend_id` | `discordbot.signups.friend_id` |
  | `discordbot.bot` | `discordbot.bot.client` |
  | `discordbot.interaction_router` | `discordbot.bot.router` |
  | `discordbot.leadership_gateway` | `discordbot.bot.leadership` |

  Update any log query that filters on `logger` with one of the old names; queries on the event
  name, `system` or `subsystem` need no change.

  The Celery task name `discordbot.membership_tasks.dispatch_membership_sync` is unchanged.

  `discordbot.signup_responses`, deprecated since #512, was removed.

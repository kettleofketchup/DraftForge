"""
Populate events E2E test data.

Creates a dedicated Events Test Org + League + test event for Playwright tests.
Grants admin access to EVENT_ADMIN_USER and site admin.
"""

from datetime import time, timedelta

from cacheops import invalidate_obj
from django.utils import timezone as tz

from app.models import CustomUser, GameType
from common.cache_utils import invalidate_after_commit
from discordbot.models import DiscordEvent
from events.constants import (
    SEAT_HOLDING_STATUSES,
    ActorRole,
    EventState,
    RepeatFrequency,
    SignupMeans,
    SignupStatus,
    VoicePresenceSource,
)
from events.models import (
    Event,
    EventRepeater,
    EventSignup,
    EventVoicePresence,
    OrgEventDefaults,
    RepeaterSubscription,
    RollCallMode,
)
from events.ready_check_constants import (
    PostCullFillMode,
    ReadyCheckLowCompletionAction,
    ReadyCheckScope,
)
from events.signups.ledger import SignupActor
from events.signups.lifecycle import process_rsvp
from league.models import League
from org.models import Organization
from org.models_profiles import PlayerDotaProfile
from tests.data import (
    ADMIN_USER,
    EVENT_ADMIN_USER,
    EVENTS_LEAGUE,
    EVENTS_LEAGUE_ALT,
    EVENTS_ORG,
    EVENTS_USERS,
)
from tests.data.models import TestUser
from tests.data.users import (
    EVENT_LEAGUE_STAFF_USER,
    STEAM_VERIFY_UNVERIFIED_USER,
    STEAM_VERIFY_VERIFIED_USER,
)
from tests.populate.constants import (
    LINE_ORDER_KEEP_PLACE_EVENT_NAME,
    STEAM_FRIEND_ID_CHECK_EVENT_NAME,
    STEAM_FRIEND_ID_CHECK_USERS,
    STEAM_VERIFY_EVENT_NAME,
    FriendIdCheckUser,
)
from tests.populate.utils import ensure_league_user, ensure_org_user
from tournament.models import Team, Tournament
from user.models import PositionsModel
from user.steam_accounts import (
    clear_steam_account_verification,
    mark_steam_account_verified,
)


def populate_events_data(force: bool = False) -> None:
    """Create dedicated Events Test Org, League, users, and a sample event."""
    print("  Populating events E2E data...")

    org, _ = Organization.objects.update_or_create(
        name=EVENTS_ORG.name,
        defaults={
            "pk": EVENTS_ORG.pk,
            "description": EVENTS_ORG.description,
            "timezone": EVENTS_ORG.timezone,
            "discord_server_id": EVENTS_ORG.discord_server_id or "",
        },
    )

    league, _ = League.objects.update_or_create(
        steam_league_id=EVENTS_LEAGUE.steam_league_id,
        defaults={
            "pk": EVENTS_LEAGUE.pk,
            "name": EVENTS_LEAGUE.name,
            "organization": org,
        },
    )

    # 2b. Create alt league (used by edit-league-and-event-fields tests for same-org swap target)
    League.objects.update_or_create(
        steam_league_id=EVENTS_LEAGUE_ALT.steam_league_id,
        defaults={
            "pk": EVENTS_LEAGUE_ALT.pk,
            "name": EVENTS_LEAGUE_ALT.name,
            "organization": org,
        },
    )

    admin_positions = PositionsModel.objects.create(
        carry=EVENT_ADMIN_USER.positions.carry if EVENT_ADMIN_USER.positions else 3,
        mid=EVENT_ADMIN_USER.positions.mid if EVENT_ADMIN_USER.positions else 3,
        offlane=EVENT_ADMIN_USER.positions.offlane if EVENT_ADMIN_USER.positions else 3,
        soft_support=(
            EVENT_ADMIN_USER.positions.soft_support if EVENT_ADMIN_USER.positions else 3
        ),
        hard_support=(
            EVENT_ADMIN_USER.positions.hard_support if EVENT_ADMIN_USER.positions else 3
        ),
    )
    admin_user, created = CustomUser.objects.update_or_create(
        pk=EVENT_ADMIN_USER.pk,
        defaults={
            "username": EVENT_ADMIN_USER.username,
            "nickname": EVENT_ADMIN_USER.nickname,
            "discordId": EVENT_ADMIN_USER.discord_id,
            "steamid": EVENT_ADMIN_USER.steam_id_64,
            "has_active_dota_mmr": True,
            "positions": admin_positions,
        },
    )
    if created:
        admin_user.set_unusable_password()
        admin_user.save()
    admin_org_user = ensure_org_user(admin_user, org, mmr=EVENT_ADMIN_USER.mmr or 4500)
    ensure_league_user(admin_user, admin_org_user, league)

    for i, user_data in enumerate(EVENTS_USERS):
        positions = PositionsModel.objects.create(
            carry=user_data.positions.carry if user_data.positions else 3,
            mid=user_data.positions.mid if user_data.positions else 3,
            offlane=user_data.positions.offlane if user_data.positions else 3,
            soft_support=user_data.positions.soft_support if user_data.positions else 3,
            hard_support=user_data.positions.hard_support if user_data.positions else 3,
        )
        user, created = CustomUser.objects.update_or_create(
            pk=user_data.pk,
            defaults={
                "username": user_data.username,
                "nickname": user_data.nickname,
                "discordId": user_data.discord_id,
                "steamid": user_data.steam_id_64,
                "has_active_dota_mmr": True,
                "positions": positions,
            },
        )
        if created:
            user.set_unusable_password()
            user.save()
        # Create OrgUser and LeagueUser with varied MMR (2000-5800)
        mmr = 2000 + (i * 200)
        org_user = ensure_org_user(user, org, mmr=mmr)
        ensure_league_user(user, org_user, league)

    # 3c. Create DotaProfiles for first 4 players with varied rank data
    dota_profiles = [
        {
            "rank_status": "active",
            "rank_medal": "Legend 3",
            "mmr": 3200,
            "pos_1": True,
            "pos_3": True,
            "pos_5": True,
            "rank_screenshot": "https://assets.kettle.sh/draftforge/discord/rank/dota2/dota2_rank.png",
        },
        {
            "rank_status": "active",
            "rank_medal": "Ancient 1",
            "mmr": 3800,
            "pos_2": True,
            "pos_4": True,
            "rank_screenshot": "https://i.imgur.com/example1.png",
        },
        {
            "rank_status": "previous",
            "rank_medal": "Divine 2",
            "mmr": None,
            "pos_1": True,
            "pos_2": True,
            "pos_5": True,
        },
        {
            "rank_status": "never",
            "battle_cup_tier": 5,
            "mmr": None,
            "pos_3": True,
            "pos_4": True,
            "pos_5": True,
            "battlecup_screenshot": "https://assets.kettle.sh/draftforge/discord/rank/dota2/battlecup_ticket.png",
        },
    ]

    for i, user_data in enumerate(EVENTS_USERS[:4]):
        profile_data = dota_profiles[i]
        user = CustomUser.objects.get(pk=user_data.pk)
        ou = ensure_org_user(user, org, mmr=2000 + (i * 200))
        PlayerDotaProfile.objects.update_or_create(
            org_user=ou,
            defaults={
                "rank_status": profile_data.get("rank_status", "never"),
                "rank_declared_at": tz.now(),
                "rank_medal": profile_data.get("rank_medal", ""),
                "mmr": profile_data.get("mmr"),
                "battle_cup_tier": profile_data.get("battle_cup_tier"),
                "rank_screenshot": profile_data.get("rank_screenshot", ""),
                "battlecup_screenshot": profile_data.get("battlecup_screenshot", ""),
                "pos_1": profile_data.get("pos_1", False),
                "pos_2": profile_data.get("pos_2", False),
                "pos_3": profile_data.get("pos_3", False),
                "pos_4": profile_data.get("pos_4", False),
                "pos_5": profile_data.get("pos_5", False),
            },
        )
    print(f"    Created {len(dota_profiles)} Dota 2 profiles with rank data")

    event_admin = CustomUser.objects.filter(pk=EVENT_ADMIN_USER.pk).first()
    site_admin = CustomUser.objects.filter(pk=ADMIN_USER.pk).first()
    org.admins.clear()
    if event_admin:
        org.admins.add(event_admin)
    if site_admin:
        org.admins.add(site_admin)
        ensure_org_user(site_admin, org, mmr=5000)
    invalidate_obj(org)

    # 4b. Add event_league_staff_tester as staff of league 7 ONLY (never of org 7)
    # This user is created in populate_test_auth_users (step 3); the league
    # assignment is deferred to here because league pk=7 is created above.

    event_league_staff = CustomUser.objects.filter(
        pk=EVENT_LEAGUE_STAFF_USER.pk
    ).first()
    if event_league_staff:
        if event_league_staff not in league.staff.all():
            league.staff.add(event_league_staff)
            print(f"    Added {event_league_staff.username} as staff of {league.name}")
        invalidate_obj(league)

    # 5. Create a sample EventRepeater + Event for E2E tests
    repeater, _ = EventRepeater.objects.update_or_create(
        organization=org,
        name="Weekly Inhouse",
        defaults={
            "description": "Weekly inhouse event for E2E tests.",
            "frequency": RepeatFrequency.WEEKLY,
            "day_of_week": 3,  # Wednesday (Sunday=0 convention)
            "time_of_day": time(20, 0),
            "starts_at": tz.now().date(),
            "generate_days_ahead": 7,
            "is_active": True,
            "created_by": event_admin or site_admin,
            "tournament_name": "Events Test Tournament",
            "tournament_league": league,
            "tournament_type": "single_elimination",
            "game_type": GameType.DOTA2,
            "draft_type": "shuffle",
            "people_per_team": 5,
            "number_of_teams": 2,
            "timezone": EVENTS_ORG.timezone,
            "auto_approve": True,
            "max_players": 10,
            "discord_notify_new_events": True,
            "discord_announcement": True,
            "discord_announcement_channel_id": "1482767177063858216",
            "discord_announcement_hours": 24,
            "discord_post_signups": True,
            "discord_post_signups_channel_id": "1482767709279096893",
        },
    )

    # Create a standalone event in signups_open state for RSVP testing
    event, _ = Event.objects.update_or_create(
        organization=org,
        name="E2E Signup Event",
        defaults={
            "description": "Standalone event for E2E signup testing.",
            "scheduled_at": tz.now() + timedelta(days=7),
            "state": EventState.SIGNUPS_OPEN,
            "created_by": event_admin or site_admin,
            "tournament_name": "E2E Signup Tournament",
            "tournament_league": league,
            "tournament_type": "single_elimination",
            "game_type": GameType.DOTA2,
            "draft_type": "shuffle",
            "people_per_team": 5,
            "number_of_teams": 2,
            "timezone": EVENTS_ORG.timezone,
            "auto_approve": True,
            "max_players": 10,
        },
    )

    # 5b. Demo events with signups (persist across test::setup for UI testing)
    demo_signup_event, _ = Event.objects.update_or_create(
        organization=org,
        name="Demo Signup Event",
        defaults={
            "description": "Event with active signups for UI viewing.",
            "scheduled_at": tz.now() + timedelta(hours=6),
            "state": EventState.SIGNUPS_OPEN,
            "created_by": event_admin or site_admin,
            "event_repeater": repeater,
            "tournament_name": "Demo Signup Tournament",
            "tournament_league": league,
            "tournament_type": "single_elimination",
            "game_type": GameType.DOTA2,
            "draft_type": "shuffle",
            "people_per_team": 5,
            "number_of_teams": 2,
            "timezone": EVENTS_ORG.timezone,
            "auto_approve": True,
            "max_players": 10,
            "discord_announcement": True,
            "discord_announcement_channel_id": "1482767177063858216",
            "discord_post_signups": True,
            "discord_post_signups_channel_id": "1482767709279096893",
            "discord_create_event": True,
            "discord_signup_reminder": True,
            "discord_signup_reminder_hours": 24,
        },
    )
    # Create DiscordEvent so the Discord tab works
    DiscordEvent.objects.update_or_create(
        event=demo_signup_event,
        defaults={"guild_id": EVENTS_ORG.discord_server_id},
    )
    for user_data in EVENTS_USERS[:6]:
        user = CustomUser.objects.get(pk=user_data.pk)
        EventSignup.objects.update_or_create(
            event=demo_signup_event,
            user=user,
            defaults={"status": SignupStatus.APPROVED},
        )
    # Subscribe site admin (kettleofketchup) to the Weekly Inhouse repeater
    if site_admin:
        RepeaterSubscription.objects.update_or_create(
            event_repeater=repeater,
            user=site_admin,
        )

    # Approval-demo event: auto_approve=False so signups stay PENDING_APPROVAL,
    # exposing the MmrApprovalModal + RankSignalsCard for admin review. Users
    # 5001-5005 already have differentiated dota_profiles (active medal w/
    # screenshot, active medal alt, previous medal, battle-cup-only, none).
    demo_approval_event, _ = Event.objects.update_or_create(
        organization=org,
        name="Demo MMR Approval Event",
        defaults={
            "description": "Pending signups across rank-signal scenarios. Click Approve on each row to see the RankSignalsCard variants.",
            "scheduled_at": tz.now() + timedelta(hours=8),
            "state": EventState.SIGNUPS_OPEN,
            "created_by": event_admin or site_admin,
            "tournament_name": "Demo Approval Tournament",
            "tournament_league": league,
            "tournament_type": "single_elimination",
            "game_type": GameType.DOTA2,
            "draft_type": "shuffle",
            "people_per_team": 5,
            "number_of_teams": 2,
            "timezone": EVENTS_ORG.timezone,
            "auto_approve": False,
            "max_players": 10,
        },
    )
    DiscordEvent.objects.update_or_create(
        event=demo_approval_event,
        defaults={"guild_id": EVENTS_ORG.discord_server_id},
    )
    for user_data in EVENTS_USERS[:5]:
        user = CustomUser.objects.get(pk=user_data.pk)
        EventSignup.objects.update_or_create(
            event=demo_approval_event,
            user=user,
            defaults={"status": SignupStatus.PENDING_APPROVAL},
        )

    demo_rollcall_event, _ = Event.objects.update_or_create(
        organization=org,
        name="Demo Roll Call Event",
        defaults={
            "description": "Event in roll call for UI viewing.",
            "scheduled_at": tz.now() + timedelta(hours=4),
            "state": EventState.ROLL_CALL,
            "created_by": event_admin or site_admin,
            "tournament_name": "Demo Rollcall Tournament",
            "tournament_league": league,
            "tournament_type": "single_elimination",
            "game_type": GameType.DOTA2,
            "draft_type": "shuffle",
            "people_per_team": 5,
            "number_of_teams": 2,
            "timezone": EVENTS_ORG.timezone,
            "roll_call_enabled": True,
            "roll_call_mode": RollCallMode.MANUAL,
            "max_players": 10,
            "discord_announcement": True,
            "discord_announcement_channel_id": "1482767177063858216",
        },
    )
    DiscordEvent.objects.update_or_create(
        event=demo_rollcall_event,
        defaults={"guild_id": EVENTS_ORG.discord_server_id},
    )
    for i, user_data in enumerate(EVENTS_USERS[:10]):
        user = CustomUser.objects.get(pk=user_data.pk)
        status = SignupStatus.CONFIRMED if i < 6 else SignupStatus.APPROVED
        EventSignup.objects.update_or_create(
            event=demo_rollcall_event,
            user=user,
            defaults={"status": status},
        )

    demo_ready_check_event, _ = Event.objects.update_or_create(
        organization=org,
        name="Demo Ready Check Event",
        defaults={
            "description": "Event with mandatory RSVP confirmation and a dropped member.",
            "scheduled_at": tz.now() + timedelta(hours=5),
            "state": EventState.SIGNUPS_OPEN,
            "created_by": event_admin or site_admin,
            "tournament_name": "Demo Ready Check Tournament",
            "tournament_league": league,
            "tournament_type": "single_elimination",
            "game_type": GameType.DOTA2,
            "draft_type": "shuffle",
            "people_per_team": 5,
            "number_of_teams": 2,
            "timezone": EVENTS_ORG.timezone,
            "max_players": 10,
            "roll_call_enabled": True,
            "roll_call_mode": RollCallMode.AUTOMATIC,
            "auto_confirm": False,
            "ready_check_scope": ReadyCheckScope.MAIN_AND_FILL,
            "ready_check_min_completion_pct": 70,
            "ready_check_low_completion_action": ReadyCheckLowCompletionAction.NON_BINDING,
            "ready_check_chase_minutes": 20,
            "start_cull_enabled": True,
            "start_cull_minutes_after": 1,
            "post_cull_fill_mode": PostCullFillMode.LINE_ORDER,
            "event_voice_channel_id": "100000000000000528",
            "voice_presence_confirms": True,
        },
    )
    for i, user_data in enumerate(EVENTS_USERS[:7]):
        user = CustomUser.objects.get(pk=user_data.pk)
        status = SignupStatus.DROPPED if i == 6 else SignupStatus.APPROVED
        EventSignup.objects.update_or_create(
            event=demo_ready_check_event,
            user=user,
            defaults={"status": status},
        )

    presence_now = tz.now()
    for i, user_data in enumerate(EVENTS_USERS[:2]):
        EventVoicePresence.objects.update_or_create(
            event=demo_ready_check_event,
            user_id=user_data.pk,
            defaults={
                "guild_id": org.discord_server_id,
                "channel_id": "100000000000000528",
                "present": i == 0,
                "source": VoicePresenceSource.FEED,
                "first_joined_at": presence_now,
                "last_joined_at": presence_now,
                "last_seen_at": presence_now,
                "last_left_at": None if i == 0 else presence_now,
            },
        )

    demo_past_event, _ = Event.objects.update_or_create(
        organization=org,
        name="Demo Completed Event",
        defaults={
            "description": "Past event that completed successfully.",
            "scheduled_at": tz.now() - timedelta(days=3),
            "state": EventState.COMPLETED,
            "created_by": event_admin or site_admin,
            "tournament_name": "Demo Completed Tournament",
            "tournament_league": league,
            "tournament_type": "single_elimination",
            "game_type": GameType.DOTA2,
            "draft_type": "shuffle",
            "people_per_team": 5,
            "number_of_teams": 2,
            "timezone": EVENTS_ORG.timezone,
            "max_players": 10,
        },
    )
    DiscordEvent.objects.update_or_create(
        event=demo_past_event,
        defaults={"guild_id": EVENTS_ORG.discord_server_id},
    )
    for user_data in EVENTS_USERS[:8]:
        user = CustomUser.objects.get(pk=user_data.pk)
        EventSignup.objects.update_or_create(
            event=demo_past_event,
            user=user,
            defaults={"status": SignupStatus.CONFIRMED},
        )

    print("    Created 5 demo events with signups (incl. Demo MMR Approval Event)")

    # 5b-i. Deadlock event with require_steam_id=True (Friend ID universal across game types)
    Event.objects.update_or_create(
        organization=org,
        name="Test Deadlock Event",
        defaults={
            "description": "Deadlock event requiring Steam ID for E2E tests.",
            "scheduled_at": tz.now() + timedelta(days=7),
            "state": EventState.SIGNUPS_OPEN,
            "created_by": event_admin or site_admin,
            "tournament_name": "Test Deadlock Tournament",
            "tournament_league": league,
            "tournament_type": "single_elimination",
            "game_type": GameType.DEADLOCK,
            "draft_type": "shuffle",
            "people_per_team": 6,
            "number_of_teams": 2,
            "min_players": 2,
            "max_players": 12,
            "timezone": EVENTS_ORG.timezone,
            "auto_approve": True,
            "require_steam_id": True,
            "hero_draft_config": {
                "schema_version": 1,
                "preset_key": "deadlock-16",
                "preset_version": "1",
            },
        },
    )

    # 5b-ii. Dota 2 event with discord_require_rank_screenshot=True (screenshot-required event)
    Event.objects.update_or_create(
        organization=org,
        name="Test Dota Event With Screenshot",
        defaults={
            "description": "Dota 2 event requiring rank screenshot for E2E tests.",
            "scheduled_at": tz.now() + timedelta(days=7),
            "state": EventState.SIGNUPS_OPEN,
            "created_by": event_admin or site_admin,
            "tournament_name": "Test Dota Screenshot Tournament",
            "tournament_league": league,
            "tournament_type": "single_elimination",
            "game_type": GameType.DOTA2,
            "draft_type": "shuffle",
            "people_per_team": 5,
            "number_of_teams": 2,
            "min_players": 2,
            "max_players": 10,
            "timezone": EVENTS_ORG.timezone,
            "auto_approve": True,
            "require_steam_id": True,
            "discord_require_rank_screenshot": True,
            "allow_active_mmr": True,
            "allow_previous_rank": True,
            "allow_battlecup_rating": True,
        },
    )
    print("    Created Deadlock + Dota screenshot-required events")

    _populate_keep_place_event(org, league, event_admin or site_admin)

    # 5c. Draft Test Tournament — ready for draft start, stable PK for browser testing

    draft_tournament, _ = Tournament.objects.update_or_create(
        pk=100,
        defaults={
            "name": "Draft Test Tournament",
            "league": league,
            "tournament_type": "single_elimination",
            "game_type": GameType.DOTA2,
            "draft_type": "shuffle",
            "people_per_team": 5,
            "number_of_teams": 2,
            "date_played": tz.now() + timedelta(hours=2),
            "timezone": EVENTS_ORG.timezone,
            "state": "in_progress",
            "discord_send_draft_link": True,
            "discord_send_herodraft_link": True,
        },
    )
    # Add 10 players (you + 9 event players)
    draft_players = [site_admin] + [
        CustomUser.objects.get(pk=u.pk) for u in EVENTS_USERS[:9]
    ]
    draft_tournament.users.set([p for p in draft_players if p])
    # Create 2 teams with captains (you + event_player_1)
    team_a, _ = Team.objects.update_or_create(
        tournament=draft_tournament,
        name="Team Alpha",
        defaults={"captain": site_admin, "draft_order": 1},
    )
    team_b, _ = Team.objects.update_or_create(
        tournament=draft_tournament,
        name="Team Beta",
        defaults={
            "captain": CustomUser.objects.get(pk=EVENTS_USERS[0].pk),
            "draft_order": 2,
        },
    )
    team_a.members.add(site_admin)
    team_b.members.add(CustomUser.objects.get(pk=EVENTS_USERS[0].pk))
    print("    Created Draft Test Tournament (pk=100) with 10 players, 2 captains")

    OrgEventDefaults.objects.update_or_create(
        organization=org,
        defaults={
            "tournament_league": league,
            "tournament_type": "double_elimination",
            "game_type": GameType.DOTA2,
            "draft_type": "shuffle",
            "people_per_team": 5,
            "number_of_teams": 2,
            "timezone": EVENTS_ORG.timezone,
            "auto_approve": True,
            "max_players": 10,
            "discord_announcement": True,
            "discord_announcement_channel_id": "1482767177063858216",
            "discord_announcement_hours": 24,
            "discord_post_signups": True,
            "discord_post_signups_channel_id": "1482767709279096893",
        },
    )

    populate_steam_verification_data(org, league, admin_user)
    populate_steam_friend_id_check_data(org, league, admin_user)

    print(
        f"    Created org={org.name} (pk={org.pk}), league={league.name} (pk={league.pk})"
    )
    print(
        f"    Created repeater={repeater.name}, event={event.name} (state={event.state})"
    )
    print("    Created org event defaults with discord channels")


def _populate_keep_place_event(
    org: Organization, league: League, created_by: CustomUser | None
) -> None:
    event, _ = Event.objects.update_or_create(
        organization=org,
        name=LINE_ORDER_KEEP_PLACE_EVENT_NAME,
        defaults={
            "description": "Both line rules off: returning members keep their place.",
            "scheduled_at": tz.now() + timedelta(days=7),
            "state": EventState.SIGNUPS_OPEN,
            "created_by": created_by,
            "tournament_name": "Line Order Keep Place Tournament",
            "tournament_league": league,
            "tournament_type": "single_elimination",
            "game_type": GameType.DOTA2,
            "draft_type": "shuffle",
            "people_per_team": 5,
            "number_of_teams": 2,
            "timezone": EVENTS_ORG.timezone,
            "auto_approve": True,
            "allow_user_signups": True,
            "max_players": 10,
            "line_withdraw_forfeits": False,
            "line_switch_restamps": False,
        },
    )
    user = CustomUser.objects.get(pk=EVENTS_USERS[0].pk)
    signup = EventSignup.objects.nocache().filter(event=event, user=user).first()
    if signup is None or signup.status not in SEAT_HOLDING_STATUSES:
        process_rsvp(
            event,
            user,
            actor=SignupActor(user=user, role=ActorRole.MEMBER, means=SignupMeans.WEB),
        )
    print(f"    Created {LINE_ORDER_KEEP_PLACE_EVENT_NAME} (both line rules off)")


def _ensure_steam_verify_user(
    data: TestUser, org: Organization, league: League
) -> CustomUser:
    user = CustomUser.objects.filter(pk=data.pk).first()
    if user is None:
        user = CustomUser(pk=data.pk, positions=PositionsModel.objects.create())
        user.set_unusable_password()
    user.username = data.username
    user.nickname = data.nickname
    user.discordId = data.discord_id
    user.steamid = data.steam_id_64
    user.has_active_dota_mmr = True
    user.save()
    org_user = ensure_org_user(user, org, mmr=data.mmr)
    ensure_league_user(user, org_user, league)
    return user


def _ensure_self_made_signup(event: Event, user: CustomUser) -> None:
    signup = EventSignup.objects.filter(event=event, user=user).first()
    if signup is None:
        process_rsvp(event, user, actor=SignupActor.system())
        return
    if signup.status != SignupStatus.RSVP or not signup.self_made:
        signup.status = SignupStatus.RSVP
        signup.self_made = True
        signup.save(update_fields=["status", "self_made"])


def populate_steam_verification_data(
    org: Organization, league: League, verifier: CustomUser
) -> None:
    """One self-signed-up member with an unverified Friend ID, one verified by org staff."""
    event, _ = Event.objects.update_or_create(
        organization=org,
        name=STEAM_VERIFY_EVENT_NAME,
        defaults={
            "description": "Pending self signups for Friend ID verification E2E.",
            "scheduled_at": tz.now() + timedelta(days=10),
            "state": EventState.SIGNUPS_OPEN,
            "created_by": verifier,
            "tournament_name": "Steam Friend ID Verify Tournament",
            "tournament_league": league,
            "tournament_type": "single_elimination",
            "game_type": GameType.DOTA2,
            "draft_type": "shuffle",
            "people_per_team": 5,
            "number_of_teams": 2,
            "timezone": EVENTS_ORG.timezone,
            "auto_approve": False,
            "max_players": 10,
        },
    )

    unverified = _ensure_steam_verify_user(STEAM_VERIFY_UNVERIFIED_USER, org, league)
    if unverified.steam_account_verified:
        clear_steam_account_verification(unverified, actor=verifier)
    _ensure_self_made_signup(event, unverified)

    verified = _ensure_steam_verify_user(STEAM_VERIFY_VERIFIED_USER, org, league)
    mark_steam_account_verified(verified, verifier, org_id=org.pk)
    _ensure_self_made_signup(event, verified)

    invalidate_obj(event)
    print(f"    Created {event.name} with an unverified and a verified Friend ID")


def restore_friend_id_check_user(user: CustomUser, state: FriendIdCheckUser) -> None:
    user.steam_account_id = state.friend_id
    user.steamid = (
        None
        if state.friend_id is None
        else state.friend_id + CustomUser.STEAM_ID_64_BASE
    )
    user.steam_account_verified_at = None
    user.steam_account_verified_by = None
    user.steam_account_verified_org = None
    user.steam_account_exists_checked_at = None
    user.steam_account_not_found_at = tz.now() if state.not_found else None
    user.steam_account_lookup_failed_at = None
    user.save(
        update_fields=[
            "steam_account_id",
            "steamid",
            *CustomUser.STEAM_VERIFICATION_FIELDS,
        ]
    )
    invalidate_after_commit(user)


def ensure_friend_id_check_signup(event: Event, user: CustomUser) -> None:
    signup = EventSignup.objects.nocache().filter(event=event, user=user).first()
    if signup is None or signup.status not in SEAT_HOLDING_STATUSES:
        process_rsvp(
            event,
            user,
            actor=SignupActor(user=user, role=ActorRole.MEMBER, means=SignupMeans.WEB),
        )


def _ensure_friend_id_check_user(
    pk: int, state: FriendIdCheckUser, org: Organization, league: League
) -> CustomUser:
    user = CustomUser.objects.filter(pk=pk).first()
    if user is None:
        user = CustomUser(pk=pk, positions=PositionsModel.objects.create())
        user.set_unusable_password()
    user.username = state.username
    user.nickname = state.nickname
    user.discordId = state.discord_id
    user.has_active_dota_mmr = True
    user.save()
    restore_friend_id_check_user(user, state)
    org_user = ensure_org_user(user, org, mmr=3200)
    ensure_league_user(user, org_user, league)
    PlayerDotaProfile.objects.update_or_create(
        org_user=org_user,
        defaults={
            "rank_status": "active",
            "rank_declared_at": tz.now(),
            "rank_medal": "Legend 3",
            "mmr": 3200,
            "pos_1": True,
            "pos_3": True,
            "pos_5": True,
        },
    )
    return user


def populate_steam_friend_id_check_data(
    org: Organization, league: League, created_by: CustomUser
) -> None:
    """Members whose Friend ID the signup check confirms, flags or leaves unconfirmed."""
    event, _ = Event.objects.update_or_create(
        organization=org,
        name=STEAM_FRIEND_ID_CHECK_EVENT_NAME,
        defaults={
            "description": "Signup Friend ID check E2E.",
            "scheduled_at": tz.now() + timedelta(days=10),
            "state": EventState.SIGNUPS_OPEN,
            "created_by": created_by,
            "tournament_name": "Steam Friend ID Check Tournament",
            "tournament_league": league,
            "tournament_type": "single_elimination",
            "game_type": GameType.DOTA2,
            "draft_type": "shuffle",
            "people_per_team": 5,
            "number_of_teams": 2,
            "timezone": EVENTS_ORG.timezone,
            "auto_approve": True,
            "allow_user_signups": True,
            "require_steam_id": True,
            "max_players": 10,
        },
    )
    for pk, state in STEAM_FRIEND_ID_CHECK_USERS.items():
        user = _ensure_friend_id_check_user(pk, state, org, league)
        if state.signed_up:
            ensure_friend_id_check_signup(event, user)
        else:
            EventSignup.objects.filter(event=event, user=user).delete()
    invalidate_obj(event)
    print(f"    Created {event.name} with {len(STEAM_FRIEND_ID_CHECK_USERS)} members")

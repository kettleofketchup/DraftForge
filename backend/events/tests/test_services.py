from datetime import timedelta

from django.utils import timezone as tz

from common.game import GameType
from events.constants import EventState, SignupStatus, SignupType
from events.models import Event, EventSignup
from events.tests.actors import SYSTEM
from events.tests.base import EventTestCase
from user.models import PositionsModel


class SignupProcessingTests(EventTestCase):
    def setUp(self):
        self.event = Event.objects.create(
            organization=self.org,
            name="Signup Test",
            scheduled_at=tz.now() + timedelta(days=7),
            state=EventState.SIGNUPS_OPEN,
            created_by=self.admin,
            tournament_name="Test",
            tournament_league=self.league,
        )

    def test_rsvp_creates_signup(self):
        from events.signups.lifecycle import process_rsvp

        signup = process_rsvp(self.event, self.user, actor=SYSTEM)
        self.assertEqual(signup.status, SignupStatus.RSVP)
        self.assertEqual(signup.signup_type, SignupType.USER)

    def test_rsvp_duplicate_raises(self):
        from events.signups.lifecycle import process_rsvp

        process_rsvp(self.event, self.user, actor=SYSTEM)
        with self.assertRaises(ValueError):
            process_rsvp(self.event, self.user, actor=SYSTEM)

    def test_rsvp_when_not_signups_open_raises(self):
        from events.signups.lifecycle import process_rsvp

        self.event.state = EventState.UPCOMING
        self.event.save(update_fields=["state"])
        with self.assertRaises(ValueError):
            process_rsvp(self.event, self.user, actor=SYSTEM)

    def test_auto_approve_requirements_met(self):
        from events.signups.lifecycle import process_rsvp

        self.event.auto_approve = True
        self.event.require_steam_id = True
        self.event.save()
        signup = process_rsvp(self.event, self.user, actor=SYSTEM)  # user has steamid
        self.assertEqual(signup.status, SignupStatus.APPROVED)

    def test_auto_approve_requirements_not_met(self):
        from events.signups.lifecycle import process_rsvp

        self.event.auto_approve = True
        self.event.require_steam_id = True
        self.event.save()
        signup = process_rsvp(
            self.event, self.user_incomplete, actor=SYSTEM
        )  # no steamid
        self.assertEqual(signup.status, SignupStatus.PENDING_APPROVAL)

    def test_auto_approve_and_auto_confirm(self):
        from events.signups.lifecycle import process_rsvp

        self.event.auto_approve = True
        self.event.auto_confirm = True
        self.event.save()
        signup = process_rsvp(self.event, self.user, actor=SYSTEM)
        self.assertEqual(signup.status, SignupStatus.CONFIRMED)

    def test_no_auto_approve_stays_rsvp(self):
        from events.signups.lifecycle import process_rsvp

        signup = process_rsvp(self.event, self.user, actor=SYSTEM)
        self.assertEqual(signup.status, SignupStatus.RSVP)

    def test_waitlist_when_max_players_reached(self):
        from events.signups.lifecycle import process_rsvp

        self.event.max_players = 1
        self.event.save()
        process_rsvp(self.event, self.user, actor=SYSTEM)
        signup2 = process_rsvp(self.event, self.user_incomplete, actor=SYSTEM)
        self.assertEqual(signup2.status, SignupStatus.WAITLISTED)
        self.assertEqual(signup2.waitlist_position, 1)

    def test_approve_signup(self):
        from events.signups.lifecycle import approve_signup, process_rsvp

        signup = process_rsvp(self.event, self.user, actor=SYSTEM)
        approved = approve_signup(signup, actor=SYSTEM)
        self.assertEqual(approved.status, SignupStatus.APPROVED)

    def test_approve_only_from_valid_states(self):
        from events.signups.lifecycle import approve_signup

        signup = EventSignup.objects.create(
            event=self.event,
            user=self.user,
            status=SignupStatus.CONFIRMED,
        )
        with self.assertRaises(ValueError):
            approve_signup(signup, actor=SYSTEM)

    def test_reject_signup(self):
        from events.signups.lifecycle import process_rsvp, reject_signup

        signup = process_rsvp(self.event, self.user, actor=SYSTEM)
        rejected = reject_signup(signup, actor=SYSTEM)
        self.assertEqual(rejected.status, SignupStatus.REJECTED)

    def test_confirm_signup(self):
        from events.signups.lifecycle import (
            approve_signup,
            confirm_signup,
            process_rsvp,
        )

        signup = process_rsvp(self.event, self.user, actor=SYSTEM)
        signup = approve_signup(signup, actor=SYSTEM)
        confirmed = confirm_signup(signup, actor=SYSTEM)
        self.assertEqual(confirmed.status, SignupStatus.CONFIRMED)

    def test_confirm_only_approved(self):
        from events.signups.lifecycle import confirm_signup, process_rsvp

        signup = process_rsvp(self.event, self.user, actor=SYSTEM)
        with self.assertRaises(ValueError):
            confirm_signup(signup, actor=SYSTEM)

    def test_cancel_signup(self):
        from events.signups.lifecycle import cancel_signup, process_rsvp

        signup = process_rsvp(self.event, self.user, actor=SYSTEM)
        cancelled = cancel_signup(signup, actor=SYSTEM)
        self.assertEqual(cancelled.status, SignupStatus.CANCELLED)

    def test_approve_with_mmr_override_sets_orguser(self):
        """Approving with mmr_override sets the Dota org MMR and has_active_dota_mmr."""
        from events.signups.lifecycle import approve_signup
        from org.models import OrgUser

        signup = EventSignup.objects.create(
            event=self.event, user=self.user, status=SignupStatus.RSVP
        )
        org_user, _ = OrgUser.objects.get_or_create(
            user=self.user, organization=self.event.organization
        )
        approve_signup(signup, mmr_override=3500, actor=SYSTEM)
        org_user.refresh_from_db()
        self.assertEqual(
            org_user.game_mmrs.nocache().get(game_type=GameType.DOTA2).mmr, 3500
        )
        self.assertTrue(org_user.has_active_dota_mmr)
        self.assertIsNotNone(org_user.dota_mmr_last_verified)

    def test_approve_without_mmr_override_unchanged(self):
        """Approving without mmr_override doesn't change the Dota org MMR."""
        from events.signups.lifecycle import approve_signup
        from org.models import OrgUser

        signup = EventSignup.objects.create(
            event=self.event, user=self.user, status=SignupStatus.RSVP
        )
        org_user, _ = OrgUser.objects.get_or_create(
            user=self.user, organization=self.event.organization
        )
        approve_signup(signup, actor=SYSTEM)
        org_user.refresh_from_db()
        self.assertFalse(org_user.game_mmrs.nocache().exists())
        self.assertFalse(org_user.has_active_dota_mmr)

    def test_check_requirements_reads_orguser(self):
        """check_requirements uses OrgUser.has_active_dota_mmr, not CustomUser."""
        from events.signups.requirements import check_requirements
        from org.models import OrgUser

        self.event.require_mmr_verified = True
        self.event.save()

        org_user, _ = OrgUser.objects.get_or_create(
            user=self.user, organization=self.event.organization
        )
        # OrgUser has_active_dota_mmr=False by default
        self.assertFalse(check_requirements(self.event, self.user))

        # Set on OrgUser (not CustomUser)
        org_user.has_active_dota_mmr = True
        org_user.save()
        self.assertTrue(check_requirements(self.event, self.user))

    def test_check_requirements_screenshot_missing_blocks_approval(self):
        """Screenshot required + missing -> check_requirements returns False."""
        from events.signups.requirements import check_requirements
        from org.models import OrgUser
        from org.models_profiles import PlayerDotaProfile

        self.event.discord_require_rank_screenshot = True
        self.event.auto_approve = True
        self.event.save()

        org_user, _ = OrgUser.objects.get_or_create(
            user=self.user, organization=self.event.organization
        )
        PlayerDotaProfile.objects.create(
            org_user=org_user,
            rank_status="active",
            rank_declared_at=tz.now(),
            rank_medal="Legend 3",
            pos_1=True,
        )
        self.assertFalse(check_requirements(self.event, self.user))

    def test_check_requirements_screenshot_present_allows_approval(self):
        """Screenshot required + present -> check_requirements returns True."""
        from events.signups.requirements import check_requirements
        from org.models import OrgUser
        from org.models_profiles import PlayerDotaProfile

        self.event.discord_require_rank_screenshot = True
        self.event.auto_approve = True
        self.event.require_steam_id = False
        self.event.require_mmr_verified = False
        self.event.require_profile_complete = False
        self.event.save()

        org_user, _ = OrgUser.objects.get_or_create(
            user=self.user, organization=self.event.organization
        )
        PlayerDotaProfile.objects.create(
            org_user=org_user,
            rank_status="active",
            rank_declared_at=tz.now(),
            rank_medal="Legend 3",
            rank_screenshot="https://i.imgur.com/example.png",
            pos_1=True,
        )
        self.assertTrue(check_requirements(self.event, self.user))

    def test_check_requirements_disallowed_rank_type(self):
        """Disallowed rank type -> check_requirements returns False."""
        from events.signups.requirements import check_requirements
        from org.models import OrgUser
        from org.models_profiles import PlayerDotaProfile

        self.event.allow_active_mmr = False
        self.event.auto_approve = True
        self.event.save()

        org_user, _ = OrgUser.objects.get_or_create(
            user=self.user, organization=self.event.organization
        )
        PlayerDotaProfile.objects.create(
            org_user=org_user,
            rank_status="active",
            rank_declared_at=tz.now(),
            rank_medal="Legend 3",
            pos_1=True,
        )
        self.assertFalse(check_requirements(self.event, self.user))


class WaitlistPromotionTests(EventTestCase):
    def setUp(self):
        self.event = Event.objects.create(
            organization=self.org,
            name="Waitlist Test",
            scheduled_at=tz.now() + timedelta(days=7),
            state=EventState.SIGNUPS_OPEN,
            created_by=self.admin,
            tournament_name="Test",
            tournament_league=self.league,
            max_players=1,
        )

    def test_cancel_promotes_next_waitlisted(self):
        from events.signups.lifecycle import cancel_signup, process_rsvp

        signup1 = process_rsvp(self.event, self.user, actor=SYSTEM)
        signup2 = process_rsvp(self.event, self.user_incomplete, actor=SYSTEM)
        self.assertEqual(signup2.status, SignupStatus.WAITLISTED)
        cancel_signup(signup1, actor=SYSTEM)
        signup2.refresh_from_db()
        self.assertIn(
            signup2.status,
            [SignupStatus.RSVP, SignupStatus.APPROVED, SignupStatus.CONFIRMED],
        )
        self.assertIsNone(signup2.waitlist_position)

    def test_reject_promotes_next_waitlisted(self):
        from events.signups.lifecycle import process_rsvp, reject_signup

        signup1 = process_rsvp(self.event, self.user, actor=SYSTEM)
        signup2 = process_rsvp(self.event, self.user_incomplete, actor=SYSTEM)
        reject_signup(signup1, actor=SYSTEM)
        signup2.refresh_from_db()
        self.assertNotEqual(signup2.status, SignupStatus.WAITLISTED)

    def test_promotion_respects_order(self):
        from app.models import CustomUser
        from events.signups.lifecycle import cancel_signup, process_rsvp

        user3 = CustomUser.objects.create_user(username="third", password="p")
        user3.positions = PositionsModel.objects.create()
        user3.save()

        signup1 = process_rsvp(self.event, self.user, actor=SYSTEM)
        signup2 = process_rsvp(self.event, self.user_incomplete, actor=SYSTEM)
        signup3 = process_rsvp(self.event, user3, actor=SYSTEM)
        self.assertEqual(signup2.waitlist_position, 1)
        self.assertEqual(signup3.waitlist_position, 2)
        self.assertLess(signup2.line_seq, signup3.line_seq)
        EventSignup.objects.filter(pk=signup2.pk).update(waitlist_position=5)
        EventSignup.objects.filter(pk=signup3.pk).update(waitlist_position=1)
        cancel_signup(signup1, actor=SYSTEM)
        signup2.refresh_from_db()
        signup3.refresh_from_db()
        self.assertNotEqual(signup2.status, SignupStatus.WAITLISTED)
        self.assertEqual(signup3.status, SignupStatus.WAITLISTED)

import math
from unittest import mock

from django.db import connection
from django.test import SimpleTestCase
from django.test.utils import CaptureQueriesContext
from structlog.testing import capture_logs

from discordbot.models import DiscordDM, DMKind
from notifications import policy
from notifications.models import (
    DeliveryStatus,
    Granularity,
    MessageDelivery,
    NotificationPreference,
    OrgNotificationPolicy,
)
from notifications.policy import (
    DeliveryResult,
    PlanOutcome,
    build_catalog,
    effective_catalog,
    plan_deliveries,
    record_results,
    undeliverable_members,
)
from notifications.registry import MESSAGE_TYPES, Channel
from notifications.tests.base import (
    NotificationTestCase,
    make_event,
    make_org,
    make_user,
)

ORG = 7
PROMOTION = "rsvp.promotion"
ROSTER_CHANGE = "rsvp.roster_change"
PRE_GAME = "rsvp.pre_game_reminder"
SERIES = "series.signup_reminder"


def _policy(**fields: object) -> OrgNotificationPolicy:
    return OrgNotificationPolicy(organization_id=ORG, **fields)


class CatalogTests(SimpleTestCase):
    def test_no_policy_uses_registry_defaults(self) -> None:
        catalog = build_catalog(None)
        self.assertEqual(
            {g.key for g in catalog.groups if g.opt_outable},
            {
                "roster_changes",
                "pre_game_reminders",
                "series_updates",
                "season_updates",
            },
        )
        self.assertEqual(catalog.granularity, Granularity.GROUP)
        self.assertTrue(catalog.dm_fallback_ephemeral)
        self.assertFalse(catalog.has_policy)
        for m in MESSAGE_TYPES:
            self.assertEqual(catalog.type(m.key).essential, m.essential_default)

    def test_policy_replaces_defaults(self) -> None:
        catalog = build_catalog(
            _policy(
                opt_out_groups=["roster_changes", "match_links"],
                essential_keys=[ROSTER_CHANGE],
                granularity=Granularity.TYPE,
                dm_fallback_ephemeral=False,
            )
        )
        self.assertEqual(
            {g.key for g in catalog.groups if g.opt_outable},
            {"roster_changes", "match_links"},
        )
        self.assertTrue(catalog.type(ROSTER_CHANGE).essential)
        self.assertFalse(catalog.type(PROMOTION).essential)
        self.assertTrue(catalog.type(PROMOTION).opt_outable)
        self.assertFalse(catalog.type(ROSTER_CHANGE).opt_outable)
        self.assertFalse(catalog.type(PRE_GAME).opt_outable)
        self.assertEqual(catalog.granularity, Granularity.TYPE)
        self.assertFalse(catalog.dm_fallback_ephemeral)

    def test_group_override_changes_display_only(self) -> None:
        catalog = build_catalog(
            _policy(group_overrides={"roster_changes": {"label": "Roster news"}})
        )
        group = catalog.group("roster_changes")
        self.assertEqual(group.label, "Roster news")
        self.assertEqual(
            group.description, "Changes to your place on an event roster or waitlist."
        )
        self.assertTrue(group.opt_outable)

    def test_locked_conduct_cannot_be_demoted(self) -> None:
        catalog = build_catalog(_policy(essential_keys=[], opt_out_groups=["conduct"]))
        self.assertFalse(catalog.group("conduct").opt_outable)
        for m in MESSAGE_TYPES:
            if m.essential_locked:
                self.assertTrue(catalog.type(m.key).essential)
                self.assertFalse(catalog.type(m.key).opt_outable)

    def test_channel_post_only_type_never_opt_outable(self) -> None:
        catalog = build_catalog(
            _policy(opt_out_groups=["attendance"], essential_keys=[])
        )
        self.assertTrue(catalog.group("attendance").opt_outable)
        self.assertFalse(catalog.type("event.start_mention").opt_outable)
        self.assertTrue(catalog.type("event.attendance_reminder").opt_outable)

    def test_resolution_order(self) -> None:
        catalog = build_catalog(_policy(granularity=Granularity.TYPE))
        o, g = ORG, None
        t, grp = f"type:{ROSTER_CHANGE}", "group:roster_changes"
        cases: list[tuple[dict[tuple[int | None, str], bool], bool]] = [
            ({}, False),
            ({(g, grp): True}, True),
            ({(g, grp): True, (g, t): False}, False),
            ({(g, t): False, (o, grp): True}, True),
            ({(o, grp): True, (o, t): False}, False),
            ({(o, grp): False, (g, t): True, (g, grp): True}, False),
            ({(o, t): True, (o, grp): False, (g, t): False}, True),
        ]
        for prefs, suppressed in cases:
            with self.subTest(prefs=prefs):
                self.assertEqual(
                    catalog.is_suppressed(ROSTER_CHANGE, prefs, org_id=ORG), suppressed
                )

    def test_group_granularity_ignores_type_scopes(self) -> None:
        catalog = build_catalog(_policy(granularity=Granularity.GROUP))
        t, grp = f"type:{ROSTER_CHANGE}", "group:roster_changes"
        self.assertFalse(catalog.is_suppressed(ROSTER_CHANGE, {(ORG, t): True}, ORG))
        self.assertFalse(catalog.is_suppressed(ROSTER_CHANGE, {(None, t): True}, ORG))
        self.assertTrue(
            catalog.is_suppressed(
                ROSTER_CHANGE, {(ORG, t): False, (None, grp): True}, ORG
            )
        )

    def test_essential_never_suppressed(self) -> None:
        prefs = {(ORG, f"type:{PROMOTION}"): True, (ORG, "group:roster_changes"): True}
        self.assertFalse(build_catalog(None).is_suppressed(PROMOTION, prefs, ORG))
        catalog = build_catalog(_policy(essential_keys=[ROSTER_CHANGE]))
        self.assertFalse(
            catalog.is_suppressed(
                ROSTER_CHANGE, {(ORG, "group:roster_changes"): True}, ORG
            )
        )

    def test_non_opt_outable_group_ignores_preferences(self) -> None:
        catalog = build_catalog(_policy(opt_out_groups=["roster_changes"]))
        self.assertFalse(
            catalog.is_suppressed(
                PRE_GAME, {(ORG, "group:pre_game_reminders"): True}, ORG
            )
        )

    def test_org_prefs_of_other_orgs_ignored(self) -> None:
        catalog = build_catalog(None)
        self.assertFalse(
            catalog.is_suppressed(
                ROSTER_CHANGE, {(ORG + 1, "group:roster_changes"): True}, ORG
            )
        )

    def test_unknown_key_raises(self) -> None:
        with self.assertRaises(KeyError):
            build_catalog(None).type("rsvp.nope")


class EffectiveCatalogTests(NotificationTestCase):
    def test_reads_org_policy(self) -> None:
        self.assertFalse(effective_catalog(self.org).has_policy)
        self.assertFalse(effective_catalog(None).has_policy)
        OrgNotificationPolicy.objects.create(
            organization=self.org, opt_out_groups=["roster_changes"]
        )
        catalog = effective_catalog(self.org.pk)
        self.assertTrue(catalog.has_policy)
        self.assertFalse(catalog.group("series_updates").opt_outable)


class PlanTests(NotificationTestCase):
    def _plan(self, key: str, users: list[int], **kw: object) -> policy.DeliveryPlan:
        kw.setdefault("organization_id", self.org.pk)
        return plan_deliveries(key, users, **kw)  # type: ignore[arg-type]

    def test_send_writes_pending_rows_with_snapshots(self) -> None:
        event = make_event(self.org, self.user)
        plan = self._plan(PROMOTION, [self.user.pk], event_id=event.pk)
        [item] = plan.items
        self.assertEqual(item.outcome, PlanOutcome.SEND)
        self.assertEqual(item.discord_user_id, self.user.discordId)
        row = MessageDelivery.objects.get(pk=item.delivery_id)
        self.assertEqual(row.status, DeliveryStatus.PENDING)
        self.assertEqual(row.message_key, PROMOTION)
        self.assertEqual(row.group_key, "roster_changes")
        self.assertTrue(row.essential)
        self.assertEqual(row.channel, Channel.DM)
        self.assertEqual(row.discord_user_id, self.user.discordId)
        self.assertEqual(
            (row.recipient_ref, row.organization_ref, row.event_ref),
            (self.user.pk, self.org.pk, event.pk),
        )
        self.assertEqual(plan.to_send, (item,))

    def test_opted_out_is_suppressed_and_recorded(self) -> None:
        NotificationPreference.objects.create(
            user=self.user, scope="group:series_updates", opted_out=True
        )
        [item] = self._plan(SERIES, [self.user.pk]).items
        self.assertEqual(item.outcome, PlanOutcome.SUPPRESSED_OPT_OUT)
        row = MessageDelivery.objects.get(pk=item.delivery_id)
        self.assertEqual(row.status, DeliveryStatus.SUPPRESSED_OPT_OUT)
        self.assertFalse(row.essential)

    def test_essential_bypasses_opt_out(self) -> None:
        NotificationPreference.objects.create(
            user=self.user, scope="group:roster_changes", opted_out=True
        )
        OrgNotificationPolicy.objects.create(
            organization=self.org, essential_keys=[PROMOTION, ROSTER_CHANGE]
        )
        for key in (PROMOTION, ROSTER_CHANGE):
            with self.subTest(key=key):
                [item] = self._plan(key, [self.user.pk]).items
                self.assertEqual(item.outcome, PlanOutcome.SEND)

    def test_org_essential_keys_can_demote_registry_default(self) -> None:
        OrgNotificationPolicy.objects.create(organization=self.org, essential_keys=[])
        NotificationPreference.objects.create(
            user=self.user, scope="group:roster_changes", opted_out=True
        )
        [item] = self._plan(PROMOTION, [self.user.pk]).items
        self.assertEqual(item.outcome, PlanOutcome.SUPPRESSED_OPT_OUT)

    def test_type_granularity_applies_type_preferences(self) -> None:
        OrgNotificationPolicy.objects.create(
            organization=self.org, granularity=Granularity.TYPE
        )
        NotificationPreference.objects.create(
            user=self.user,
            organization=self.org,
            scope=f"type:{ROSTER_CHANGE}",
            opted_out=True,
        )
        [item] = self._plan(ROSTER_CHANGE, [self.user.pk]).items
        self.assertEqual(item.outcome, PlanOutcome.SUPPRESSED_OPT_OUT)
        OrgNotificationPolicy.objects.filter(organization=self.org).update(
            granularity=Granularity.GROUP
        )
        [item] = self._plan(ROSTER_CHANGE, [self.user.pk]).items
        self.assertEqual(item.outcome, PlanOutcome.SEND)

    def test_no_discord_is_skipped(self) -> None:
        user = make_user(discord=False)
        [item] = self._plan(PROMOTION, [user.pk]).items
        self.assertEqual(item.outcome, PlanOutcome.SKIPPED_NO_DISCORD)
        row = MessageDelivery.objects.get(pk=item.delivery_id)
        self.assertEqual(row.status, DeliveryStatus.SKIPPED_NO_DISCORD)
        self.assertEqual(row.discord_user_id, "")

    def test_ephemeral_channel_does_not_need_discord_link_check(self) -> None:
        user = make_user(discord=False)
        [item] = self._plan(
            "rsvp.signup_receipt", [user.pk], channel=Channel.EPHEMERAL
        ).items
        self.assertEqual(item.outcome, PlanOutcome.SEND)

    def test_repeated_dedupe_key_is_duplicate(self) -> None:
        first = self._plan(SERIES, [self.user.pk], dedupe_scope="series:1")
        second = self._plan(SERIES, [self.user.pk], dedupe_scope="series:1")
        [a], [b] = first.items, second.items
        self.assertEqual(a.outcome, PlanOutcome.SEND)
        self.assertEqual(b.outcome, PlanOutcome.DUPLICATE)
        self.assertEqual(b.delivery_id, a.delivery_id)
        self.assertEqual(b.existing_status, DeliveryStatus.PENDING)
        self.assertEqual(MessageDelivery.objects.count(), 1)
        self.assertEqual(
            MessageDelivery.objects.get().dedupe_key, f"series:1:{self.user.pk}"
        )

    def test_suppressed_or_skipped_rows_do_not_hold_the_dedupe_key(self) -> None:
        pref = NotificationPreference.objects.create(
            user=self.user, scope="group:series_updates", opted_out=True
        )
        unlinked = make_user(discord=False)
        first = self._plan(SERIES, [self.user.pk, unlinked.pk], dedupe_scope="s:2")
        self.assertEqual(
            [i.outcome for i in first.items],
            [PlanOutcome.SUPPRESSED_OPT_OUT, PlanOutcome.SKIPPED_NO_DISCORD],
        )
        pref.opted_out = False
        pref.save()
        unlinked.discordId = "970000000000999999"
        unlinked.save()
        second = self._plan(SERIES, [self.user.pk, unlinked.pk], dedupe_scope="s:2")
        self.assertEqual([i.outcome for i in second.items], [PlanOutcome.SEND] * 2)
        third = self._plan(SERIES, [self.user.pk, unlinked.pk], dedupe_scope="s:2")
        self.assertEqual([i.outcome for i in third.items], [PlanOutcome.DUPLICATE] * 2)

    def test_duplicate_carries_current_decision_and_policy_flags(self) -> None:
        first = self._plan(SERIES, [self.user.pk], dedupe_scope="s:3")
        self.assertEqual(first.items[0].decision, None)
        self.assertFalse(first.essential)
        self.assertTrue(first.dm_fallback_ephemeral)
        NotificationPreference.objects.create(
            user=self.user, scope="group:series_updates", opted_out=True
        )
        [item] = self._plan(SERIES, [self.user.pk], dedupe_scope="s:3").items
        self.assertEqual(
            (item.outcome, item.decision),
            (PlanOutcome.DUPLICATE, PlanOutcome.SUPPRESSED_OPT_OUT),
        )
        self.assertTrue(self._plan(PROMOTION, [self.user.pk]).essential)

    def test_dedupe_race_retries_once(self) -> None:
        def racing_lookup(keys: list[str]) -> dict[str, tuple[int, str]]:
            if not racing_lookup.raced:  # type: ignore[attr-defined]
                racing_lookup.raced = True  # type: ignore[attr-defined]
                MessageDelivery.objects.create(
                    message_key=SERIES,
                    group_key="series_updates",
                    channel="dm",
                    dedupe_key=f"s:{self.user.pk}",
                )
                return {}
            return real_lookup(keys)

        racing_lookup.raced = False  # type: ignore[attr-defined]
        real_lookup = policy.planning._existing_dedupe
        with mock.patch.object(policy.planning, "_existing_dedupe", racing_lookup):
            [item] = self._plan(SERIES, [self.user.pk], dedupe_scope="s").items
        self.assertEqual(item.outcome, PlanOutcome.DUPLICATE)
        self.assertEqual(MessageDelivery.objects.count(), 1)

    def test_duplicate_recipients_collapse_and_unknown_skipped(self) -> None:
        other = make_user()
        plan = self._plan(PROMOTION, [self.user.pk, other.pk, self.user.pk, 999_999])
        self.assertEqual([i.user_id for i in plan.items], [self.user.pk, other.pk])
        self.assertEqual(MessageDelivery.objects.count(), 2)

    def test_bad_key_or_channel_raises(self) -> None:
        with self.assertRaises(ValueError):
            self._plan("rsvp.nope", [self.user.pk])
        with self.assertRaises(ValueError):
            self._plan(PROMOTION, [self.user.pk], channel=Channel.EPHEMERAL)

    def test_counts(self) -> None:
        NotificationPreference.objects.create(
            user=self.user, scope="group:series_updates", opted_out=True
        )
        other = make_user(discord=False)
        plan = self._plan(SERIES, [self.user.pk, other.pk, make_user().pk])
        self.assertEqual(
            plan.counts(),
            {
                "send": 1,
                "suppressed_opt_out": 1,
                "duplicate": 0,
                "skipped_no_discord": 1,
            },
        )

    def test_logs_policy_subsystem(self) -> None:
        with capture_logs() as logs:
            self._plan(PROMOTION, [self.user.pk])
        [entry] = [e for e in logs if e["event"] == "deliveries_planned"]
        self.assertEqual(entry["system"], "notifications")
        self.assertEqual(entry["subsystem"], "policy")
        self.assertEqual(entry["send"], 1)

    def test_query_count_is_constant(self) -> None:
        OrgNotificationPolicy.objects.create(organization=self.org)
        few = [make_user().pk]
        many = [make_user().pk for _ in range(250)]
        for i, pk in enumerate(many[:50]):
            NotificationPreference.objects.create(
                user_id=pk,
                organization=self.org if i % 2 else None,
                scope="group:series_updates",
                opted_out=True,
            )
        with CaptureQueriesContext(connection) as small:
            self._plan(SERIES, few, dedupe_scope="q1")
        fields = [f for f in MessageDelivery._meta.concrete_fields if not f.primary_key]
        batch = connection.ops.bulk_batch_size(fields, many) or len(many)
        insert_batches = math.ceil(len(many) / batch)
        with self.assertNumQueries(len(small.captured_queries) - 1 + insert_batches):
            plan = self._plan(SERIES, many, dedupe_scope="q2")
        self.assertEqual(plan.counts()["suppressed_opt_out"], 50)
        self.assertEqual(MessageDelivery.objects.count(), 251)
        self.assertLessEqual(len(small.captured_queries), 10)


class RetentionTests(NotificationTestCase):
    def test_event_and_org_deletion_keep_rows_and_refs(self) -> None:
        org = make_org()
        event = make_event(org, self.user)
        [item] = plan_deliveries(
            PROMOTION, [self.user.pk], organization_id=org.pk, event_id=event.pk
        ).items
        event_pk, org_pk = event.pk, org.pk
        event.delete()
        row = MessageDelivery.objects.get(pk=item.delivery_id)
        self.assertIsNone(row.event_id)
        self.assertEqual(row.event_ref, event_pk)
        org.delete()
        row.refresh_from_db()
        self.assertIsNone(row.organization_id)
        self.assertEqual(row.organization_ref, org_pk)
        self.assertEqual(row.recipient_ref, self.user.pk)


class RecordResultsTests(NotificationTestCase):
    def _pending(self, key: str = PROMOTION) -> int:
        [item] = plan_deliveries(key, [self.user.pk], organization_id=self.org.pk).items
        assert item.delivery_id is not None
        return item.delivery_id

    def test_records_sent_and_failed(self) -> None:
        sent, failed = self._pending(), self._pending()
        ledger = DiscordDM.objects.create(
            kind=DMKind.choices[0][0], idempotency_key="notify-test-1"
        )
        summary = record_results(
            [
                DeliveryResult(sent, DeliveryStatus.SENT, dm_id=ledger.pk),
                DeliveryResult(
                    failed, DeliveryStatus.FAILED, error_code=50007, http_status=403
                ),
            ]
        )
        self.assertEqual((summary.updated, summary.ignored), (2, 0))
        s = MessageDelivery.objects.get(pk=sent)
        self.assertEqual((s.status, s.dm_id), ("sent", ledger.pk))
        self.assertIsNotNone(s.sent_at)
        f = MessageDelivery.objects.get(pk=failed)
        self.assertEqual(
            (f.status, f.error_code, f.http_status), ("failed", 50007, 403)
        )
        self.assertIsNone(f.sent_at)

    def test_ignores_bad_transitions(self) -> None:
        pk = self._pending()
        record_results([DeliveryResult(pk, DeliveryStatus.SENT)])
        with capture_logs() as logs:
            summary = record_results(
                [
                    DeliveryResult(pk, DeliveryStatus.FAILED),
                    DeliveryResult(999_999, DeliveryStatus.SENT),
                    DeliveryResult(pk, DeliveryStatus.PENDING),
                ]
            )
        self.assertEqual((summary.updated, summary.ignored), (0, 3))
        self.assertEqual(MessageDelivery.objects.get(pk=pk).status, "sent")
        self.assertTrue(any(e["event"] == "delivery_result_ignored" for e in logs))

    def test_failed_dm_can_fall_back_to_ephemeral(self) -> None:
        pk = self._pending()
        record_results([DeliveryResult(pk, DeliveryStatus.FAILED, error_code=50007)])
        summary = record_results(
            [DeliveryResult(pk, DeliveryStatus.EPHEMERAL_FALLBACK, error_code=50007)]
        )
        self.assertEqual(summary.updated, 1)
        self.assertEqual(
            MessageDelivery.objects.get(pk=pk).status, DeliveryStatus.EPHEMERAL_FALLBACK
        )

    def test_send_outcomes_from_pending(self) -> None:
        for status in (
            DeliveryStatus.UNKNOWN,
            DeliveryStatus.SKIPPED_NO_DISCORD,
            DeliveryStatus.SKIPPED_TEST,
        ):
            with self.subTest(status=status):
                pk = self._pending()
                summary = record_results([DeliveryResult(pk, status)])
                self.assertEqual(summary.updated, 1)
                row = MessageDelivery.objects.get(pk=pk)
                self.assertEqual(row.status, status)
                self.assertIsNone(row.sent_at)

    def test_failed_can_be_resent(self) -> None:
        for status in (
            DeliveryStatus.SENT,
            DeliveryStatus.FAILED,
            DeliveryStatus.UNKNOWN,
            DeliveryStatus.SKIPPED_TEST,
        ):
            with self.subTest(status=status):
                pk = self._pending()
                record_results(
                    [DeliveryResult(pk, DeliveryStatus.FAILED, error_code=500)]
                )
                summary = record_results([DeliveryResult(pk, status)])
                self.assertEqual(summary.updated, 1)
                self.assertEqual(MessageDelivery.objects.get(pk=pk).status, status)

    def test_dm_link_is_one_to_one_and_must_exist(self) -> None:
        first, second, third = self._pending(), self._pending(), self._pending()
        ledger = DiscordDM.objects.create(
            kind=DMKind.choices[0][0], idempotency_key="notify-link-1"
        )
        record_results([DeliveryResult(first, DeliveryStatus.SENT, dm_id=ledger.pk)])
        with capture_logs() as logs:
            summary = record_results(
                [
                    DeliveryResult(second, DeliveryStatus.SENT, dm_id=ledger.pk),
                    DeliveryResult(third, DeliveryStatus.SENT, dm_id=999_999),
                ]
            )
        self.assertEqual((summary.updated, summary.ignored), (2, 0))
        rows = MessageDelivery.objects.in_bulk([first, second, third])
        self.assertEqual(rows[first].dm_id, ledger.pk)
        self.assertEqual((rows[second].status, rows[second].dm_id), ("sent", None))
        self.assertIsNone(rows[third].dm_id)
        skipped = [e for e in logs if e["event"] == "delivery_dm_link_skipped"]
        self.assertEqual(len(skipped), 2)

    def test_failure_without_code_takes_ledger_code(self) -> None:
        pk = self._pending()
        ledger = DiscordDM.objects.create(
            kind=DMKind.choices[0][0],
            idempotency_key="notify-link-3",
            status="failed",
            error_code=50007,
            http_status=403,
        )
        record_results([DeliveryResult(pk, DeliveryStatus.FAILED, dm_id=ledger.pk)])
        row = MessageDelivery.objects.get(pk=pk)
        self.assertEqual(
            (row.status, row.error_code, row.http_status, row.dm_id),
            ("failed", 50007, 403, ledger.pk),
        )

    def test_unconfirmed_send_can_become_suppressed(self) -> None:
        for prior in (None, DeliveryStatus.FAILED):
            with self.subTest(prior=prior):
                pk = self._pending()
                if prior:
                    record_results([DeliveryResult(pk, prior, error_code=50007)])
                summary = record_results(
                    [DeliveryResult(pk, DeliveryStatus.SUPPRESSED_OPT_OUT)]
                )
                self.assertEqual(summary.updated, 1)
                row = MessageDelivery.objects.get(pk=pk)
                self.assertEqual(row.error_code, 50007 if prior else None)

    def test_skip_after_unconfirmed_send_frees_the_dedupe_key(self) -> None:
        [first] = plan_deliveries(
            SERIES, [self.user.pk], organization_id=self.org.pk, dedupe_scope="s:9"
        ).items
        assert first.delivery_id is not None
        record_results([DeliveryResult(first.delivery_id, "suppressed_opt_out")])
        self.assertIsNone(MessageDelivery.objects.get(pk=first.delivery_id).dedupe_key)
        [again] = plan_deliveries(
            SERIES, [self.user.pk], organization_id=self.org.pk, dedupe_scope="s:9"
        ).items
        self.assertEqual(again.outcome, PlanOutcome.SEND)

    def test_same_dm_twice_in_one_batch_links_once(self) -> None:
        first, second = self._pending(), self._pending()
        ledger = DiscordDM.objects.create(
            kind=DMKind.choices[0][0], idempotency_key="notify-link-2"
        )
        record_results(
            [
                DeliveryResult(first, DeliveryStatus.SENT, dm_id=ledger.pk),
                DeliveryResult(second, DeliveryStatus.SENT, dm_id=ledger.pk),
            ]
        )
        linked = MessageDelivery.objects.filter(dm_id=ledger.pk)
        self.assertEqual(list(linked.values_list("pk", flat=True)), [first])

    def test_suppressed_can_become_ephemeral_opted_out(self) -> None:
        NotificationPreference.objects.create(
            user=self.user, scope="group:roster_changes", opted_out=True
        )
        pk = self._pending(ROSTER_CHANGE)
        summary = record_results(
            [DeliveryResult(pk, DeliveryStatus.EPHEMERAL_OPTED_OUT)]
        )
        self.assertEqual(summary.updated, 1)


class UndeliverableTests(NotificationTestCase):
    def test_latest_attempted_dm_per_member(self) -> None:
        event = make_event(self.org, self.user)
        ok_then_fail = self.user
        fail_then_ok = make_user()
        fail_then_other_ok = make_user()
        failed_then_pending = make_user()
        closed = make_user()
        no_discord = make_user(discord=False)

        def plan(key: str, user_pk: int) -> int:
            [item] = plan_deliveries(
                key, [user_pk], organization_id=self.org.pk, event_id=event.pk
            ).items
            assert item.delivery_id is not None
            return item.delivery_id

        receipt, check = "rsvp.signup_receipt", "rsvp.reachability_check"
        steps: list[tuple[str, int, str, int | None]] = [
            (receipt, ok_then_fail.pk, "sent", None),
            (check, ok_then_fail.pk, "failed", 50007),
            (receipt, fail_then_ok.pk, "failed", 50007),
            (receipt, fail_then_ok.pk, "sent", None),
            (receipt, fail_then_other_ok.pk, "failed", 50007),
            (PROMOTION, fail_then_other_ok.pk, "sent", None),
            (receipt, failed_then_pending.pk, "failed", 50007),
            (receipt, closed.pk, "ephemeral_fallback", 50007),
        ]
        for key, user_pk, status, code in steps:
            record_results(
                [DeliveryResult(plan(key, user_pk), status, error_code=code)]
            )
        plan(PROMOTION, failed_then_pending.pk)
        plan(receipt, no_discord.pk)

        result = {m.user_id: m for m in undeliverable_members(event.pk)}
        self.assertEqual(
            set(result),
            {ok_then_fail.pk, failed_then_pending.pk, closed.pk, no_discord.pk},
        )
        self.assertEqual(result[ok_then_fail.pk].error_code, 50007)
        self.assertEqual(result[ok_then_fail.pk].message_key, check)
        self.assertEqual(result[closed.pk].status, "ephemeral_fallback")
        self.assertEqual(result[no_discord.pk].status, "skipped_no_discord")
        with self.assertNumQueries(1):
            undeliverable_members(event.pk)
        self.assertEqual(undeliverable_members(event.pk + 1000), [])

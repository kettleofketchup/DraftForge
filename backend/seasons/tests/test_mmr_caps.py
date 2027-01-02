from django.test import SimpleTestCase

from seasons.models.choices import MemberRole
from seasons.services.mmr_caps import (
    CapViolation,
    EffectiveCaps,
    RosterEntry,
    change_violations,
    find_violations,
    roster_mmr,
)


def P(uid: int) -> RosterEntry:
    return RosterEntry(user_id=uid, role=MemberRole.PLAYER)


def S(uid: int) -> RosterEntry:
    return RosterEntry(user_id=uid, role=MemberRole.SUBSTITUTE)


FIVE = [P(1), P(2), P(3), P(4), P(5)]
FIVE_5000 = {uid: 5000 for uid in range(1, 6)}


class FindViolationsTest(SimpleTestCase):
    def test_no_caps_no_violations(self) -> None:
        caps = EffectiveCaps(team_total=None, player_max=None)
        self.assertEqual(
            find_violations(caps, FIVE, {uid: 15000 for uid in range(1, 6)}), []
        )

    def test_total_at_cap_allowed(self) -> None:
        caps = EffectiveCaps(team_total=25000, player_max=None)
        self.assertEqual(find_violations(caps, FIVE, FIVE_5000), [])

    def test_total_plus_one_rejected(self) -> None:
        caps = EffectiveCaps(team_total=24999, player_max=None)
        self.assertEqual(
            find_violations(caps, FIVE, FIVE_5000),
            [
                CapViolation(
                    kind="team_total",
                    limit=24999,
                    actual=25000,
                    member_user_id=None,
                    input_user_ids=frozenset(range(1, 6)),
                )
            ],
        )

    def test_player_at_cap_allowed(self) -> None:
        caps = EffectiveCaps(team_total=None, player_max=6500)
        self.assertEqual(find_violations(caps, [P(1)], {1: 6500}), [])

    def test_player_plus_one_rejected(self) -> None:
        caps = EffectiveCaps(team_total=None, player_max=6500)
        self.assertEqual(
            find_violations(caps, [P(1), P(7)], {1: 3000, 7: 6501}),
            [
                CapViolation(
                    kind="player_max",
                    limit=6500,
                    actual=6501,
                    member_user_id=7,
                    input_user_ids=frozenset({7}),
                )
            ],
        )

    def test_substitute_excluded_from_total_but_checked_by_player_cap(self) -> None:
        caps = EffectiveCaps(team_total=25000, player_max=6500)
        violations = find_violations(caps, [*FIVE, S(9)], {**FIVE_5000, 9: 7000})
        self.assertEqual(len(violations), 1)
        self.assertEqual(violations[0].kind, "player_max")
        self.assertEqual(violations[0].member_user_id, 9)
        self.assertEqual(violations[0].actual, 7000)

    def test_missing_and_zero_mmr_count_zero_and_never_violate(self) -> None:
        caps = EffectiveCaps(team_total=5000, player_max=1)
        entries = [P(1), P(2), S(3)]
        mmrs = {2: 0, 3: 0}
        self.assertEqual(find_violations(caps, entries, mmrs), [])
        summary = roster_mmr(entries, mmrs)
        self.assertEqual(summary.total, 0)
        self.assertEqual(summary.unknown_user_ids, frozenset({1, 2, 3}))
        self.assertIsNone(summary.average)
        self.assertIsNone(summary.max_member_mmr)
        self.assertIsNone(summary.max_member_user_id)

    def test_player_max_reported_before_team_total(self) -> None:
        caps = EffectiveCaps(team_total=20000, player_max=6500)
        mmrs = {**FIVE_5000, 3: 7000, 4: 6800}
        violations = find_violations(caps, FIVE, mmrs)
        self.assertEqual(
            [v.kind for v in violations], ["player_max", "player_max", "team_total"]
        )
        self.assertEqual([v.member_user_id for v in violations[:2]], [3, 4])

    def test_player_max_ties_ordered_by_user_id(self) -> None:
        caps = EffectiveCaps(team_total=None, player_max=6500)
        violations = find_violations(caps, [P(8), P(2)], {8: 7000, 2: 7000})
        self.assertEqual([v.member_user_id for v in violations], [2, 8])

    def test_only_total_cap(self) -> None:
        caps = EffectiveCaps(team_total=24000, player_max=None)
        mmrs = {**FIVE_5000, 1: 9000}
        self.assertEqual(
            [v.kind for v in find_violations(caps, FIVE, mmrs)], ["team_total"]
        )

    def test_only_player_cap(self) -> None:
        caps = EffectiveCaps(team_total=None, player_max=8000)
        mmrs = {**FIVE_5000, 1: 9000}
        self.assertEqual(
            [v.kind for v in find_violations(caps, FIVE, mmrs)], ["player_max"]
        )

    def test_team_total_input_ids_are_counted_players(self) -> None:
        caps = EffectiveCaps(team_total=100, player_max=None)
        entries = [P(1), P(2), S(3)]
        mmrs = {1: 4000, 2: 0, 3: 3000}
        (violation,) = find_violations(caps, entries, mmrs)
        self.assertEqual(violation.input_user_ids, roster_mmr(entries, mmrs).player_ids)
        self.assertEqual(violation.input_user_ids, frozenset({1, 2}))


class RosterMmrTest(SimpleTestCase):
    def test_roster_mmr_average_excludes_unknown_and_substitutes(self) -> None:
        entries = [P(1), P(2), P(3), S(4)]
        summary = roster_mmr(entries, {1: 6000, 2: 4000, 3: 0, 4: 3000})
        self.assertEqual(summary.average, 5000)
        self.assertEqual(summary.total, 10000)
        self.assertEqual(summary.max_member_mmr, 6000)
        self.assertEqual(summary.max_member_user_id, 1)
        self.assertEqual(summary.unknown_user_ids, frozenset({3}))
        self.assertEqual(summary.player_ids, frozenset({1, 2, 3}))

    def test_max_member_includes_substitutes(self) -> None:
        summary = roster_mmr([P(1), S(2)], {1: 3000, 2: 7000})
        self.assertEqual(summary.max_member_mmr, 7000)
        self.assertEqual(summary.max_member_user_id, 2)

    def test_average_rounds(self) -> None:
        summary = roster_mmr([P(1), P(2), P(3)], {1: 1000, 2: 1000, 3: 1001})
        self.assertEqual(summary.average, 1000)


class ChangeViolationsTest(SimpleTestCase):
    def test_over_total_team_can_add_low_substitute(self) -> None:
        caps = EffectiveCaps(team_total=20000, player_max=6500)
        before = FIVE
        after = [*FIVE, S(6)]
        mmrs = {**FIVE_5000, 6: 2000}
        self.assertEqual(change_violations(caps, before, after, 6, "add", mmrs), [])

    def test_over_total_team_can_demote_player(self) -> None:
        caps = EffectiveCaps(team_total=20000, player_max=None)
        before = FIVE
        after = [P(1), P(2), P(3), P(4), S(5)]
        self.assertEqual(
            change_violations(caps, before, after, 5, "role", FIVE_5000), []
        )

    def test_add_valid_player_with_teammate_above_player_cap_is_allowed_and_teammate_not_named(
        self,
    ) -> None:
        caps = EffectiveCaps(team_total=None, player_max=6500)
        before = [P(1), P(2)]
        after = [P(1), P(2), P(3)]
        mmrs = {1: 7000, 2: 3000, 3: 4000}
        self.assertEqual(change_violations(caps, before, after, 3, "add", mmrs), [])

    def test_sub_to_player_raising_over_total_refused(self) -> None:
        caps = EffectiveCaps(team_total=25000, player_max=6500)
        before = [P(1), P(2), P(3), P(4), S(5), S(6)]
        after = [P(1), P(2), P(3), P(4), S(5), P(6)]
        mmrs = {1: 5000, 2: 5000, 3: 5000, 4: 5000, 5: 5000, 6: 6000}
        violations = change_violations(caps, before, after, 6, "role", mmrs)
        self.assertEqual(
            violations,
            [
                CapViolation(
                    kind="team_total",
                    limit=25000,
                    actual=26000,
                    member_user_id=None,
                    input_user_ids=frozenset({1, 2, 3, 4, 6}),
                )
            ],
        )

    def test_role_change_skips_player_max(self) -> None:
        caps = EffectiveCaps(team_total=25000, player_max=6500)
        before = [P(1), P(2), P(3), S(4)]
        after = [P(1), P(2), P(3), P(4)]
        mmrs = {1: 5000, 2: 5000, 3: 5000, 4: 7000}
        self.assertEqual(change_violations(caps, before, after, 4, "role", mmrs), [])

    def test_add_over_player_cap_names_added_member(self) -> None:
        caps = EffectiveCaps(team_total=None, player_max=6500)
        before = [P(1), P(2)]
        after = [P(1), P(2), S(3)]
        mmrs = {1: 7000, 2: 3000, 3: 6600}
        self.assertEqual(
            change_violations(caps, before, after, 3, "add", mmrs),
            [
                CapViolation(
                    kind="player_max",
                    limit=6500,
                    actual=6600,
                    member_user_id=3,
                    input_user_ids=frozenset({3}),
                )
            ],
        )

    def test_add_player_breaking_total_and_player_cap_orders_player_max_first(
        self,
    ) -> None:
        caps = EffectiveCaps(team_total=25000, player_max=6500)
        before = [P(1), P(2), P(3), P(4)]
        after = [P(1), P(2), P(3), P(4), P(5)]
        mmrs = {1: 5000, 2: 5000, 3: 5000, 4: 5000, 5: 7000}
        violations = change_violations(caps, before, after, 5, "add", mmrs)
        self.assertEqual([v.kind for v in violations], ["player_max", "team_total"])
        self.assertEqual(violations[1].actual, 27000)

    def test_add_player_to_over_total_team_refused_even_when_low(self) -> None:
        caps = EffectiveCaps(team_total=20000, player_max=None)
        before = [P(1), P(2), P(3), P(4)]
        after = [*before, P(5)]
        mmrs = {**FIVE_5000, 5: 100}
        violations = change_violations(caps, before, after, 5, "add", mmrs)
        self.assertEqual([v.kind for v in violations], ["team_total"])

    def test_add_player_at_total_cap_allowed(self) -> None:
        caps = EffectiveCaps(team_total=25000, player_max=5000)
        before = [P(1), P(2), P(3), P(4)]
        self.assertEqual(change_violations(caps, before, FIVE, 5, "add", FIVE_5000), [])

    def test_add_player_with_no_mmr_never_violates(self) -> None:
        caps = EffectiveCaps(team_total=10000, player_max=6500)
        before = [P(1), P(2), P(3)]
        after = [*before, P(4)]
        mmrs = {1: 5000, 2: 5000, 3: 5000}
        self.assertEqual(change_violations(caps, before, after, 4, "add", mmrs), [])

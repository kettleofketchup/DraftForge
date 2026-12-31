from collections.abc import Iterable, Mapping
from typing import Any
from unittest import mock

from django.http import QueryDict
from django.test import RequestFactory, SimpleTestCase

from orgsites.policy.inputs import (
    NOT_IDS,
    SHARED_UNCHECKED,
    ForeignId,
    UndeclaredField,
    check_input,
    clean_id,
    is_id_like,
)
from orgsites.policy.rules import (
    SITE_ORG,
    Field,
    Forced,
    Hooked,
    Lookup,
    Owned,
    Resolver,
    Unchecked,
)

ORG_A = 7
ROW = Resolver("ROW", lambda look: {"1": ORG_A, "2": ORG_A, "9": 8}.get(look.raw))
UUID_TEXT = "6f1c0c34-6c0f-4a5b-9d0e-3b1f7f3f0a11"


def find_league(look: Lookup) -> int | None:
    return look.kwargs.get("owner_without_league") if look.raw == "" else ROW.find(look)


LEAGUE = Resolver("LEAGUE", find_league)


class IdLikeNameTests(SimpleTestCase):
    def test_ids(self) -> None:
        for name in (
            "id",
            "pk",
            "ids",
            "pks",
            "gameid",
            "org_id",
            "organization",
            "event_repeater",
            "tournament_league",
            "target_league",
            "winning_team",
            "tournamentId",
            "tournamentID",
            "tournamentIDs",
            "radiantTeam",
            "org_user",
            "league_user",
            "captains",
            "matches",
            "series",
            "league[]",
            "context.organization_id",
            "team1",
            "TEAM",
        ):
            with self.subTest(name=name):
                self.assertTrue(is_id_like(name))

    def test_not_ids(self) -> None:
        for name in (
            "people_per_team",
            "number_of_teams",
            "min_events",
            "has_repeater",
            "rules_template",
            "by_connection",
            "team_name",
            "league_name",
            "valid",
            "target",
            "12",
            "",
        ):
            with self.subTest(name=name):
                self.assertFalse(is_id_like(name))

    def test_every_listed_name_has_a_reason(self) -> None:
        for name, reason in (*NOT_IDS.items(), *SHARED_UNCHECKED.items()):
            with self.subTest(name=name):
                self.assertTrue(reason.strip())

    def test_the_exceptions_would_otherwise_count_as_ids(self) -> None:
        names = tuple(NOT_IDS)
        with mock.patch.dict(NOT_IDS, clear=True):
            for name in names:
                with self.subTest(name=name):
                    self.assertTrue(is_id_like(name))

    def test_membership_rows_are_never_shared(self) -> None:
        for name in ("org_user", "league_user", "captain", "captains", "member"):
            self.assertNotIn(name, SHARED_UNCHECKED)


class CleanIdTests(SimpleTestCase):
    def test_accepted(self) -> None:
        hex_text = UUID_TEXT.replace("-", "")
        for value, expected in (
            (12, "12"),
            ("12", "12"),
            (UUID_TEXT, UUID_TEXT),
            (hex_text, hex_text),
        ):
            with self.subTest(value=value):
                self.assertEqual(clean_id(value), expected)

    def test_refused(self) -> None:
        for value in (
            "１２",
            "+1",
            " 1",
            "1 ",
            "1\n",
            "-1",
            -1,
            1.0,
            True,
            "",
            None,
            "1,2",
            "1_0",
            {},
            "9" * 21,
            f"{{{UUID_TEXT}}}",
        ):
            with self.subTest(value=value):
                self.assertIsNone(clean_id(value))


class CheckInputTests(SimpleTestCase):
    def check(
        self,
        value: Any,
        fields: Mapping[str, Any] | None = None,
        opaque: Iterable[str] = (),
        **kwargs: Any,
    ) -> None:
        rule = Owned(body=fields, opaque=opaque)
        lookup = Lookup(RequestFactory().get("/"), ORG_A, "", kwargs, {})
        check_input(value, rule.body, lookup, opaque=rule.opaque)

    def assertUndeclared(self, name: str, value: Any, *args: Any) -> None:
        with self.assertRaises(UndeclaredField) as caught:
            self.check(value, *args)
        self.assertEqual(caught.exception.name, name)

    def assertForeign(self, value: Any, fields: Mapping[str, Any]) -> None:
        with self.assertRaises(ForeignId):
            self.check(value, fields)

    def test_plain_values_pass(self) -> None:
        self.check({"name": "Cup", "rows": [{"mmr": 5}], "people_per_team": 5})
        self.check({})

    def test_a_declared_id_must_belong_to_the_site(self) -> None:
        self.check({"league_id": 1}, {"league_id": ROW})
        self.check({"league_id": "1"}, {"league_id": ROW})
        for value in (9, "9", 404, "１", True, 1.0, " 1", {"pk": 1}, [[9]]):
            with self.subTest(value=value):
                self.assertForeign({"league_id": value}, {"league_id": ROW})

    def test_every_id_in_a_list_is_checked(self) -> None:
        self.check({"teams": [1, 2]}, {"teams": ROW})
        self.check({"teams": []}, {"teams": ROW})
        self.assertForeign({"teams": [1, 9]}, {"teams": ROW})

    def test_a_repeated_id_is_looked_up_once(self) -> None:
        find = mock.Mock(return_value=ORG_A)
        counted = Resolver("COUNTED", find)
        fields = {
            "teams": counted,
            "rows.pk": counted,
            "league": Field(counted, null="keep_owner"),
        }
        hex_text = UUID_TEXT.replace("-", "")
        for body, lookups in (
            ({"teams": [1] * 1000}, 1),
            ({"teams": [1, "1", "01", "001"]}, 1),
            ({"rows": [{"pk": 1}] * 1000}, 1),
            ({"teams": [1] * 5, "rows": [{"pk": 1}] * 5}, 1),
            ({"teams": [UUID_TEXT, UUID_TEXT.upper(), hex_text]}, 1),
            ({"league": [None, ""] * 500}, 1),
            ({"teams": [1, 2, 1, 2]}, 2),
        ):
            with self.subTest(body=str(body)[:60]):
                find.reset_mock()
                self.check(body, fields)
                self.assertEqual(find.call_count, lookups)

    def test_an_accepted_id_counts_for_its_own_resolver_only(self) -> None:
        nobody = Resolver("NOBODY", lambda look: None)
        self.assertForeign(
            {"teams": [1], "league": 1}, {"teams": ROW, "league": nobody}
        )
        self.assertForeign({"teams": [1, 1, 9]}, {"teams": ROW})

    def test_nested_ids(self) -> None:
        fields = {"radiantTeam.pk": ROW, "context.organization_id": ROW}
        own = {"radiantTeam": {"pk": 1}, "context": {"organization_id": 1}}
        self.check(own, fields)
        self.check({"radiantTeam": [{"pk": 1}, {"pk": 2}]}, fields)
        self.assertForeign({"radiantTeam": {"pk": 9}}, fields)
        self.assertForeign({"radiantTeam": [{"pk": 1}, {"pk": 9}]}, fields)
        self.assertForeign({"context": {"organization_id": 9}}, fields)
        self.assertUndeclared("radiantTeam", {"radiantTeam": 9}, fields)
        self.assertUndeclared("radiantTeam", {"radiantTeam": [{"pk": 1}, 9]}, fields)
        self.assertUndeclared(
            "radiantTeam.league_id", {"radiantTeam": {"pk": 1, "league_id": 1}}, fields
        )

    def test_a_field_can_be_an_id_or_an_object(self) -> None:
        fields = {"team": ROW, "team.pk": ROW}
        self.check({"team": 1}, fields)
        self.check({"team": {"pk": 1}}, fields)
        self.assertForeign({"team": 9}, fields)
        self.assertForeign({"team": {"pk": 9}}, fields)

    def test_undeclared_ids_at_any_depth(self) -> None:
        self.assertUndeclared("tournament_pk", {"tournament_pk": 1})
        self.assertUndeclared("context.org_id", {"context": {"org_id": 1}})
        self.assertUndeclared("rows.league", {"rows": [{"x": 1}, {"league": 1}]})
        self.assertUndeclared("rows.team", {"rows": [[{"team": 1}]]})
        self.assertUndeclared("org_user", {"org_user": {"name": "x"}})
        self.assertUndeclared("captains", {"captains": []})
        self.assertUndeclared("league_id", [{"name": "x"}, {"league_id": 1}])

    def test_a_body_of_bare_values_is_refused(self) -> None:
        for value in ([1, 2], 5, "5"):
            with self.subTest(value=value):
                self.assertUndeclared("", value)

    def test_undeclared_flags_and_nulls_under_a_noun_pass(self) -> None:
        self.check({"organization": None, "league": True})
        self.assertUndeclared("organization_id", {"organization_id": None})
        self.assertUndeclared("organization_id", {"organization_id": True})

    def test_null_is_decided_per_field(self) -> None:
        for null in (None, ""):
            with self.subTest(null=null):
                body = {"league_id_write": null}
                self.check(body, {"league_id_write": Field(LEAGUE, null="allow")})
                self.assertForeign(body, {"league_id_write": LEAGUE})
                keep = {"league_id_write": Field(LEAGUE, null="keep_owner")}
                self.check(body, keep, owner_without_league=ORG_A)
                for owner in (None, 8):
                    with self.assertRaises(ForeignId):
                        self.check(body, keep, owner_without_league=owner)

    def test_required_fields(self) -> None:
        required = {"organization": Field(ROW, required=True)}
        nested = {"context.organization_id": Field(ROW, required=True)}
        self.check({"organization": 1}, required)
        self.check({"context": {"organization_id": 1}}, nested)
        for body in ({}, {"organization": None}, {"organization": []}, [], [{}]):
            with self.subTest(body=body):
                self.assertForeign(body, required)
        self.assertForeign([{"organization": 1}, {}], required)
        self.assertForeign({"context": {}}, nested)
        self.assertForeign({"context": []}, nested)

    def test_shared_and_declared_unchecked(self) -> None:
        self.check({"user_id": 9, "rows": [{"user_id": 9}]})
        self.check({"channel_id": "9"}, {"channel_id": Unchecked("Discord channel")})
        self.assertUndeclared("users.team_id", {"users": [{"team_id": 9}]})

    def test_a_declaration_overrides_the_shared_list(self) -> None:
        self.assertForeign({"user_id": 9}, {"user_id": ROW})

    def test_opaque_subtree(self) -> None:
        body = {"answers": {"team": 9, "x": [{"league_id": 9}]}}
        self.check(body, None, ("answers",))
        self.assertUndeclared("answers.team", body)
        self.check({"survey": body}, None, ("survey.answers",))

    def test_form_values(self) -> None:
        form = dict(QueryDict("org_user=1&org_user=9&note=x").lists())
        self.assertForeign(form, {"org_user": ROW})
        self.assertUndeclared("org_user", form)


class RuleTests(SimpleTestCase):
    def test_a_required_field_never_takes_null(self) -> None:
        with self.assertRaises(ValueError):
            Field(ROW, required=True, null="allow")

    def test_only_forced_queries_take_the_site_organization(self) -> None:
        rule = Forced(query={"organization": SITE_ORG, "league": ROW})
        self.assertEqual(rule.site_params, {"organization"})
        self.assertEqual(rule.query, {"league": Field(ROW)})
        for wrong in ({"query": {"org": SITE_ORG}}, {"body": {"org": SITE_ORG}}):
            with self.assertRaises(TypeError):
                Owned(**wrong)

    def test_an_attached_hook_declares_nothing_itself(self) -> None:
        with self.assertRaises(TypeError):
            Owned(hook=Hooked("names", test="a.b", body={"league": ROW}))

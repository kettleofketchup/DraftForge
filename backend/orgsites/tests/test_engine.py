import json
from typing import Any
from unittest import mock
from uuid import uuid4

from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import HttpResponse
from django.test import Client, SimpleTestCase, override_settings
from django.urls import resolve

from orgsites import policy
from orgsites.policy import rules
from orgsites.policy.rules import Refused
from orgsites.tests import sample_urls
from orgsites.tests.base import OrgSiteTestCase

NOT_HERE = {"detail": "Not found.", "code": "not_on_this_site"}


@override_settings(ROOT_URLCONF=sample_urls.__name__)
class EngineTests(OrgSiteTestCase):
    def setUp(self) -> None:
        super().setUp()
        sample_urls.CALLS.clear()
        sample_urls.READ_FORM.clear()
        patcher = mock.patch(
            "orgsites.policy.engine.route_policies", return_value=sample_urls.POLICY
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client: Client = self.on_site("riverside")
        self.a = self.org_a.pk
        self.b = self.org_b.pk

    def assertRefused(self, response: HttpResponse) -> None:
        self.assertEqual((response.status_code, response.json()), (404, NOT_HERE))
        self.assertEqual(sample_urls.CALLS, [])

    def assertCode(self, response: HttpResponse, status: int, code: str) -> None:
        self.assertEqual(
            (response.status_code, response.json()["code"]), (status, code)
        )
        self.assertEqual(sample_urls.CALLS, [])

    def send(self, url: str, body: Any, method: str = "post") -> HttpResponse:
        return getattr(self.client, method)(url, body, content_type="application/json")

    def test_own_and_foreign_ids(self) -> None:
        for route in ("owned", "router"):
            with self.subTest(route=route):
                self.assertRefused(self.client.get(f"/{route}/{self.b}/"))
                self.assertRefused(self.client.get(f"/{route}/99999999/"))
                self.assertEqual(
                    self.client.get(f"/{route}/{self.a}/").status_code, 200
                )
                sample_urls.CALLS.clear()

    async def test_own_and_foreign_ids_async(self) -> None:
        client = self.on_site_async("riverside")
        self.assertRefused(await client.get(f"/owned/{self.b}/"))
        self.assertEqual((await client.get(f"/owned/{self.a}/")).status_code, 200)

    def test_only_the_organization_site_is_limited(self) -> None:
        response = self.on_canonical().get(f"/owned/{self.b}/")
        self.assertEqual(response.status_code, 200)

    def test_missing_route_method_refusal_and_login(self) -> None:
        self.assertRefused(self.client.get("/no-rule/"))
        self.assertRefused(self.client.options("/no-rule/"))
        self.assertRefused(self.client.delete(f"/owned/{self.a}/"))
        self.assertRefused(self.client.get("/refused/"))
        self.assertRefused(self.client.options("/refused/"))
        self.assertRefused(self.client.get("/login-start/"))

    def test_head_uses_the_get_rule(self) -> None:
        self.assertEqual(self.client.head(f"/owned/{self.a}/").status_code, 200)
        self.assertEqual(self.client.head(f"/owned/{self.b}/").status_code, 404)
        self.assertEqual(self.client.head("/create/").status_code, 404)

    def test_options_checks_the_url_and_hides_the_query(self) -> None:
        self.assertRefused(self.client.options(f"/owned/{self.b}/"))
        response = self.client.options(f"/owned/{self.a}/?organization={self.b}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.wsgi_request.META["QUERY_STRING"], "")
        self.assertEqual(response.wsgi_request.GET, {})
        self.assertCode(
            self.client.options("/write/", {"organization_id": self.b}),
            415,
            "unsupported_media_type",
        )

    def test_options_never_runs_a_plain_function(self) -> None:
        self.assertRefused(self.client.options("/function/"))
        self.assertRefused(self.client.options(f"/function/?organization={self.b}"))
        self.assertEqual(
            self.client.get(f"/function/?organization={self.b}").json()["query"],
            {"organization": [str(self.a)]},
        )
        self.assertEqual(self.client.options("/class/").status_code, 200)

    def test_format_suffix_and_unnamed_values(self) -> None:
        self.assertRefused(self.client.get(f"/router/{self.a}.json"))
        self.assertRefused(self.client.get("/positional/5/"))

    def test_only_plain_digits_are_ids(self) -> None:
        a = self.a
        wide = "".join(chr(0xFF10 + int(digit)) for digit in str(a))
        for value in (wide, f"+{a}", f" {a}", f"{a}\n", f"-{a}", "x"):
            with self.subTest(value=value):
                self.assertRefused(
                    self.client.get("/router/" + value.replace("\n", "%0A") + "/")
                )
                self.assertRefused(self.client.get("/write/", {"organization": value}))
                self.assertRefused(self.send("/write/", {"organization_id": value}))

    def test_an_object_without_owner_is_refused(self) -> None:
        self.assertRefused(self.client.get("/ownerless/1/"))

    def test_undeclared_url_ids(self) -> None:
        for name in ("owned", "hooked", "forced", "neutral"):
            with (
                self.subTest(rule=name),
                mock.patch("orgsites.policy.engine.log") as log,
            ):
                self.assertRefused(self.client.get(f"/undeclared/{name}/{self.a}/"))
                self.assertEqual(log.error.call_args.kwargs["kwarg"], "pk")
        self.assertRefused(self.client.get(f"/undeclared/uuid/{uuid4()}/"))
        self.assertEqual(self.client.get("/account/5/").status_code, 200)

    def test_plain_kwargs(self) -> None:
        self.assertRefused(self.client.get("/game/dota/"))
        entry = {("game/<str:game>/", "game"): "dota or deadlock"}
        with mock.patch.dict(rules.PLAIN_KWARGS, entry):
            for value in ("7", "１２", "+1", "1_0", str(uuid4())):
                with self.subTest(value=value):
                    self.assertRefused(self.client.get(f"/game/{value}/"))
            self.assertRefused(self.client.get("/other-game/dota/"))
            self.assertCode(
                self.send("/game/dota/", {"game": 1}), 400, "undeclared_field"
            )
            self.assertEqual(self.client.get("/game/dota/").status_code, 200)

    def test_query_ids(self) -> None:
        self.assertRefused(self.client.get("/write/", {"organization": self.b}))
        self.assertRefused(
            self.client.get("/write/", {"organization": [self.a, self.b]})
        )
        response = self.client.get("/write/", {"tournament": 1})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            (response.json()["code"], response.json()["field"]),
            ("undeclared_field", "tournament"),
        )
        response = self.client.get("/write/", {"organization": self.a, "page": "2"})
        self.assertEqual(
            response.json()["query"], {"organization": [str(self.a)], "page": ["2"]}
        )

    def test_dropped_parameters(self) -> None:
        for url in ("/write/", "/forced/"):
            with self.subTest(url=url):
                response = self.client.get(f"{url}?open_signups=1&open_signups=2&q=a+b")
                self.assertNotIn("open_signups", response.json()["query"])
                self.assertNotIn("open_signups", response.json()["query_string"])
                self.assertEqual(response.json()["query"]["q"], ["a b"])

    def test_forced_parameters_replace_the_whole_set(self) -> None:
        response = self.client.get(
            f"/forced/?organization={self.b}&organization={self.a}&page=2"
        )
        body = response.json()
        self.assertEqual(body["query"], {"organization": [str(self.a)], "page": ["2"]})
        self.assertEqual(body["query_string"], f"page=2&organization={self.a}")
        self.assertEqual(body["full_path"], f"/forced/?{body['query_string']}")
        self.assertEqual(
            self.client.get("/forced/").json()["query"], {"organization": [str(self.a)]}
        )
        sample_urls.CALLS.clear()
        self.assertRefused(self.client.get("/forced/", {"league": self.b}))

    async def test_forced_parameters_async(self) -> None:
        client = self.on_site_async("riverside")
        response = await client.get(f"/forced/?organization={self.b}")
        body = response.json()
        self.assertEqual(body["full_path"], f"/forced/?organization={self.a}")
        self.assertEqual(body["query"], {"organization": [str(self.a)]})

    def test_a_cached_view_keys_on_the_forced_path(self) -> None:
        response = self.client.get(f"/cached/?organization={self.b}")
        self.assertEqual(
            response.json(), {"full_path": f"/cached/?organization={self.a}"}
        )

    def test_body_ids(self) -> None:
        self.assertRefused(self.send("/write/", {"organization_id": self.b}))
        self.assertRefused(self.send("/write/", {"teams": [{"pk": self.b}]}))
        response = self.send("/write/", {"rows": [{"event_id": 1}]})
        self.assertEqual(response.json()["field"], "rows.event_id")
        self.assertCode(response, 400, "undeclared_field")
        body = {"organization_id": self.a, "teams": [{"pk": self.a}], "name": "Ü"}
        response = self.send("/write/", body)
        self.assertEqual((response.status_code, response.json()["data"]), (200, body))

    def test_a_body_is_checked_on_every_method(self) -> None:
        response = self.client.generic(
            "GET",
            "/write/",
            json.dumps({"organization_id": self.b}),
            content_type="application/json",
        )
        self.assertCode(response, 400, "undeclared_field")

    def test_refusals_name_the_field_in_the_log(self) -> None:
        with mock.patch("orgsites.refusals.log") as log:
            self.send("/write/", {"event_id": 1})
        self.assertEqual(log.info.call_args.kwargs["reason"], "undeclared_field")
        self.assertEqual(log.info.call_args.kwargs["field"], "event_id")

    def test_clearing_a_field_that_can_decide_the_owner(self) -> None:
        url = f"/owned/{self.a}/"
        response = self.send(url, {"league_id_write": None}, "patch")
        self.assertEqual(response.status_code, 200)
        sample_urls.CALLS.clear()
        elsewhere = rules.Resolver("LEAGUE", lambda look: self.b)
        rule = rules.Owned(
            pk=sample_urls.ORG,
            body={"league_id_write": rules.Field(elsewhere, null="keep_owner")},
        )
        with mock.patch.dict(sample_urls.POLICY, {"owned/<int:pk>/": {"PATCH": rule}}):
            self.assertRefused(self.send(url, {"league_id_write": None}, "patch"))

    def test_a_required_field_must_be_sent(self) -> None:
        self.assertRefused(self.send("/create/", {}))
        self.assertRefused(self.client.generic("POST", "/create/"))
        self.assertRefused(self.send("/create/", {"organization": None}))
        self.assertEqual(
            self.send("/create/", {"organization": self.a}).status_code, 200
        )

    def test_content_types(self) -> None:
        body = json.dumps({"organization_id": self.a})
        for content_type in (
            "application/json",
            "application/json; charset=utf-8",
            "application/json; charset=UTF-8",
        ):
            with self.subTest(content_type=content_type):
                response = self.client.post("/write/", body, content_type=content_type)
                self.assertEqual(response.status_code, 200)
        sample_urls.CALLS.clear()
        for content_type, raw in (
            ("application/json; charset=utf-16", body.encode("utf-16")),
            ("application/json; charset=utf-7", body.encode()),
            ("application/x-www-form-urlencoded", f"organization_id={self.a}"),
            ("text/plain", body),
            ("", body),
        ):
            with self.subTest(content_type=content_type):
                self.assertCode(
                    self.client.generic("POST", "/write/", raw, content_type),
                    415,
                    "unsupported_media_type",
                )

    def test_unreadable_json(self) -> None:
        for raw in (
            b"{",
            b'{"a": "\xff"}',
            '{"a": 1}'.encode("utf-16"),
            b"[" * 200_000,
        ):
            with self.subTest(raw=raw[:12]):
                self.assertCode(
                    self.client.post("/write/", raw, content_type="application/json"),
                    400,
                    "invalid_body",
                )

    def test_multipart_only_where_declared(self) -> None:
        self.assertCode(
            self.client.post("/write/", {"organization_id": self.a}),
            415,
            "unsupported_media_type",
        )
        response = self.client.post("/upload/", {"organization": self.a, "note": "x"})
        self.assertEqual(response.json()["data"]["note"], "x")
        self.assertEqual(sample_urls.READ_FORM, [False])
        sample_urls.CALLS.clear()
        self.assertRefused(self.client.post("/upload/", {"organization": self.b}))
        self.assertCode(
            self.client.post("/upload/", {"league": 1}), 400, "undeclared_field"
        )
        self.assertCode(
            self.client.post("/upload/", {"team": SimpleUploadedFile("a.txt", b"1")}),
            400,
            "undeclared_field",
        )

    def test_the_form_reader_can_end_the_request(self) -> None:
        response = self.client.post(
            "/upload/", {"organization": self.a}, headers={"x-too-large": "1"}
        )
        self.assertEqual(
            (response.status_code, response.json()), (413, {"error": "too_large"})
        )
        self.assertEqual(sample_urls.CALLS, [])

    @override_settings(DATA_UPLOAD_MAX_MEMORY_SIZE=10)
    def test_an_oversize_body_is_djangos_error(self) -> None:
        with self.assertLogs("django.security.RequestDataTooBig"):
            response = self.send("/write/", {"name": "x" * 50})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(sample_urls.CALLS, [])


class RoutePoliciesTests(SimpleTestCase):
    def build(self, *tables: rules.RoutePolicies) -> dict[str, dict[str, rules.Rule]]:
        return policy.merge_policies(tables)

    def test_methods_are_split(self) -> None:
        rule = Refused("sample")
        self.assertEqual(
            self.build({"a/": {"PUT PATCH": rule}}),
            {"a/": {"PUT": rule, "PATCH": rule}},
        )

    def test_duplicates_raise(self) -> None:
        rule = Refused("sample")
        with self.assertRaisesMessage(ValueError, "a/"):
            self.build({"a/": {"GET": rule}}, {"a/": {"POST": rule}})
        with self.assertRaisesMessage(ValueError, "a/"):
            self.build({"a/": {"GET POST": rule, "GET": rule}})

    def test_the_site_answer_is_served(self) -> None:
        route = resolve("/api/site/").route
        self.assertIn("GET", policy.route_policies()[route])

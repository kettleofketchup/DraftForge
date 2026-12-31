"""Routes and rules for testing the policy engine. Not part of the real site."""

from typing import Any

from cacheops import cached_as
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.urls import path, re_path
from django.views import View
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response

from org.models import Organization
from orgsites.policy.resolvers import ORG
from orgsites.policy.rules import (
    SITE_ORG,
    Field,
    Forced,
    Hooked,
    Login,
    Lookup,
    Neutral,
    Owned,
    Refused,
    Resolver,
    RoutePolicies,
    Unchecked,
)

CALLS: list[str] = []
READ_FORM: list[bool] = []


@api_view(["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"])
@permission_classes([AllowAny])
def echo(request: Request, *args: Any, **kwargs: Any) -> Response:
    CALLS.append(request.method)
    return Response(
        {
            "kwargs": {name: str(value) for name, value in kwargs.items()},
            "data": request.data,
            "query": dict(request.query_params.lists()),
            "query_string": request.META["QUERY_STRING"],
            "full_path": request.get_full_path(),
        }
    )


@api_view(["GET"])
@permission_classes([AllowAny])
def cached_echo(request: Request) -> Response:
    @cached_as(Organization, extra=request.get_full_path(), timeout=60)
    def build() -> dict[str, str]:
        return {"full_path": request.get_full_path()}

    return Response(build())


def plain_function(request: HttpRequest) -> JsonResponse:
    CALLS.append(request.method)
    return JsonResponse({"query": dict(request.GET.lists())})


class ClassView(View):
    def get(self, request: HttpRequest) -> JsonResponse:
        return JsonResponse({})


def read_form(request: HttpRequest) -> HttpResponse | None:
    READ_FORM.append(hasattr(request, "_post"))
    if request.headers.get("X-Too-Large"):
        return JsonResponse({"error": "too_large"}, status=413)
    return None


def _find_league(look: Lookup) -> int | None:
    """Clearing the league leaves the object with the organization in the URL."""
    return int(look.kwargs["pk"]) if look.raw == "" else ORG.find(look)


OWNERLESS = Resolver("OWNERLESS", lambda look: None)
LEAGUE = Resolver("LEAGUE", _find_league)
HOOK = Hooked("names people", test="orgsites.tests.test_engine.EngineTests")

urlpatterns = [
    path("owned/<int:pk>/", echo),
    re_path(r"^router/(?P<pk>[^/.]+)/$", echo),
    re_path(r"^router/(?P<pk>[^/.]+)\.(?P<format>[a-z0-9]+)/?$", echo),
    re_path(r"^positional/([0-9]+)/$", echo),
    path("ownerless/<int:pk>/", echo),
    path("account/<int:user_id>/", echo),
    path("write/", echo),
    path("create/", echo),
    path("upload/", echo),
    path("forced/", echo),
    path("cached/", cached_echo),
    path("function/", plain_function),
    path("class/", ClassView.as_view()),
    path("undeclared/owned/<int:pk>/", echo),
    path("undeclared/hooked/<int:pk>/", echo),
    path("undeclared/forced/<int:pk>/", echo),
    path("undeclared/neutral/<int:pk>/", echo),
    path("undeclared/uuid/<uuid:thing>/", echo),
    path("game/<str:game>/", echo),
    path("other-game/<str:game>/", echo),
    path("refused/", echo),
    path("login-start/", echo),
    path("no-rule/", echo),
]

POLICY: RoutePolicies = {
    "owned/<int:pk>/": {
        "GET": Owned(pk=ORG),
        "PATCH": Owned(
            pk=ORG, body={"league_id_write": Field(LEAGUE, null="keep_owner")}
        ),
    },
    r"^router/(?P<pk>[^/.]+)/$": {"GET": Owned(pk=ORG)},
    r"^router/(?P<pk>[^/.]+)\.(?P<format>[a-z0-9]+)/?$": {"GET": Owned(pk=ORG)},
    "^positional/([0-9]+)/$": {"GET": Neutral("sample")},
    "ownerless/<int:pk>/": {"GET": Owned(pk=OWNERLESS)},
    "account/<int:user_id>/": {"GET": Neutral("sample", user_id=Unchecked("account"))},
    "write/": {
        "GET": Owned(query={"organization": ORG}, drop=("open_signups",)),
        "POST": Owned(body={"organization_id": ORG, "teams.pk": ORG}, hook=HOOK),
        "PUT": Owned(body={"organization_id": ORG}),
    },
    "create/": {"POST": Owned(body={"organization": Field(ORG, required=True)})},
    "upload/": {"POST": Owned(body={"organization": ORG}, multipart=read_form)},
    "forced/": {
        "GET": Forced(
            query={"organization": SITE_ORG, "league": ORG}, drop=("open_signups",)
        )
    },
    "function/": {"GET": Forced(query={"organization": SITE_ORG})},
    "class/": {"GET": Neutral("sample")},
    "cached/": {"GET": Forced(query={"organization": SITE_ORG})},
    "undeclared/owned/<int:pk>/": {"GET": Owned()},
    "undeclared/hooked/<int:pk>/": {
        "GET": Hooked("sample", test="orgsites.tests.test_engine.EngineTests")
    },
    "undeclared/forced/<int:pk>/": {"GET": Forced(query={})},
    "undeclared/neutral/<int:pk>/": {"GET": Neutral("sample")},
    "undeclared/uuid/<uuid:thing>/": {"GET": Neutral("sample")},
    "game/<str:game>/": {"GET": Neutral("sample"), "POST": Neutral("sample")},
    "other-game/<str:game>/": {"GET": Neutral("sample")},
    "refused/": {"GET": Refused("sample")},
    "login-start/": {"GET": Login()},
}

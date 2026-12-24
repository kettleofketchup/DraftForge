from django.test import SimpleTestCase
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory
from rest_framework.views import APIView

from seasons import errors


class _Raises(APIView):
    authentication_classes: list[type] = []
    permission_classes: list[type] = []
    exc: Exception | None = None

    def get(self, request: Request) -> Response:
        assert self.exc is not None
        raise self.exc


def _render(exc: Exception) -> Response:
    view = _Raises.as_view(exc=exc)
    return view(APIRequestFactory().get("/"))


class SeasonErrorsTest(SimpleTestCase):
    def test_season_error_renders_400_detail_and_code(self) -> None:
        response = _render(errors.season_error("season_frozen", "Frozen."))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data, {"detail": "Frozen.", "code": "season_frozen"})

    def test_season_denied_renders_403_detail_and_code(self) -> None:
        response = _render(errors.season_denied("not_captain", "Not yours."))
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.data, {"detail": "Not yours.", "code": "not_captain"})

    def test_forbidden_codes_set(self) -> None:
        self.assertEqual(
            errors.FORBIDDEN_CODES,
            {
                "not_league_eligible",
                "roster_locked",
                "conflict_of_interest",
                "not_captain",
                "mmr_override_forbidden",
            },
        )

from django.apps import apps
from django.test import SimpleTestCase
from django.urls import Resolver404, resolve


class TangoesRemovedTest(SimpleTestCase):
    def test_tangoes_routes_are_gone(self) -> None:
        for path in ("/api/jokes/tangoes/", "/api/jokes/tangoes/buy/"):
            with self.subTest(path=path), self.assertRaises(Resolver404):
                resolve(path)

    def test_joke_model_is_gone(self) -> None:
        with self.assertRaises(LookupError):
            apps.get_model("app", "Joke")

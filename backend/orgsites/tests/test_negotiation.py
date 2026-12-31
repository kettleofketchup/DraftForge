from rest_framework.settings import api_settings

from orgsites.negotiation import SiteContentNegotiation
from orgsites.tests.base import OrgSiteTestCase

URL = "/api/site/"


class NegotiationTests(OrgSiteTestCase):
    def test_it_is_the_default(self) -> None:
        self.assertIs(
            api_settings.DEFAULT_CONTENT_NEGOTIATION_CLASS, SiteContentNegotiation
        )

    def test_an_organization_site_never_answers_html(self) -> None:
        client = self.on_site("riverside")
        for query, accept, status in (
            ("", "text/html", 406),
            ("?format=api", "*/*", 404),
            ("?format=api", "text/html", 404),
            ("", "text/html,application/xhtml+xml,*/*;q=0.8", 200),
            ("?format=json", "*/*", 200),
        ):
            with self.subTest(query=query, accept=accept):
                response = client.get(URL + query, headers={"accept": accept})
                self.assertEqual(response.status_code, status)
                self.assertEqual(response["Content-Type"], "application/json")
                response.json()

    def test_the_canonical_host_still_answers_html(self) -> None:
        client = self.on_canonical()
        for query, accept in (("", "text/html"), ("?format=api", "*/*")):
            with self.subTest(query=query):
                response = client.get(URL + query, headers={"accept": accept})
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response["Content-Type"].startswith("text/html"))

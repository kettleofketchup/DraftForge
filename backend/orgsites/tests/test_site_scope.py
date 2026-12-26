from django.http import HttpRequest
from django.test import SimpleTestCase

from common.site_scope import (
    current_site_organization_id,
    site_organization_id,
    site_scope,
)


class SiteScopeTests(SimpleTestCase):
    def test_nested_scopes_restore_the_outer_one(self) -> None:
        self.assertIsNone(current_site_organization_id())
        with site_scope(1):
            with self.assertRaises(ValueError), site_scope(2):
                self.assertEqual(current_site_organization_id(), 2)
                raise ValueError
            self.assertEqual(current_site_organization_id(), 1)
        self.assertIsNone(current_site_organization_id())

    def test_a_request_without_a_site(self) -> None:
        self.assertIsNone(site_organization_id(HttpRequest()))

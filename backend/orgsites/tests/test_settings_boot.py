"""Web and worker read ORG_SITE_BASE_DOMAIN through one parser."""

import os
import subprocess
import sys

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase

from config.org_sites import OrgSitesConfig

SETTINGS_MODULES = ("backend.settings", "config.settings_celery")
MALFORMED = (
    "https://df.test",
    "df.test:443",
    ".df.test",
    "DF.test",
    "df.test.",
    "df.test/path",
    "df..test",
    "*.df.test",
    "df test",
)


class ParserTests(SimpleTestCase):
    def test_unset_or_blank_is_off(self) -> None:
        for env in ({}, {"ORG_SITE_BASE_DOMAIN": ""}, {"ORG_SITE_BASE_DOMAIN": " "}):
            with self.subTest(env=env):
                self.assertEqual(OrgSitesConfig.from_env(env).base_domain, "")

    def test_accepts_a_bare_lowercase_domain(self) -> None:
        for value in ("df.test", "localhost", "my-site.example.test"):
            with self.subTest(value=value):
                config = OrgSitesConfig.from_env({"ORG_SITE_BASE_DOMAIN": f" {value} "})
                self.assertEqual(config.base_domain, value)

    def test_refuses_anything_else(self) -> None:
        for value in MALFORMED:
            with (
                self.subTest(value=value),
                self.assertRaisesMessage(ImproperlyConfigured, "ORG_SITE_BASE_DOMAIN"),
            ):
                OrgSitesConfig.from_env({"ORG_SITE_BASE_DOMAIN": value})


class SettingsBootTests(SimpleTestCase):
    def run_code(
        self, code: str, module: str, base_domain: str
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-c", code],
            cwd=settings.BASE_DIR,
            env={
                **os.environ,
                "DJANGO_SETTINGS_MODULE": module,
                "ORG_SITE_BASE_DOMAIN": base_domain,
            },
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )

    def test_worker_boots_with_and_without_a_base_domain(self) -> None:
        code = (
            "from config.celery_light import app\n"
            "app.loader.import_default_modules()\n"
            "from django.conf import settings\n"
            "print(repr(settings.ORG_SITE_BASE_DOMAIN))"
        )
        for value in ("", "df.test"):
            with self.subTest(value=value):
                result = self.run_code(code, "config.settings_celery", value)
                self.assertEqual(result.returncode, 0, result.stderr[-3000:])
                self.assertEqual(result.stdout.strip().splitlines()[-1], repr(value))

    def test_both_settings_modules_hold_the_same_value(self) -> None:
        code = (
            "from django.conf import settings; "
            "print(repr(settings.ORG_SITE_BASE_DOMAIN))"
        )
        for module in SETTINGS_MODULES:
            for value in ("", "df.test"):
                with self.subTest(module=module, value=value):
                    result = self.run_code(code, module, value)
                    self.assertEqual(result.returncode, 0, result.stderr[-3000:])
                    self.assertEqual(
                        result.stdout.strip().splitlines()[-1], repr(value)
                    )

    def test_both_settings_modules_refuse_a_malformed_value(self) -> None:
        for module in SETTINGS_MODULES:
            for value in MALFORMED[:4]:
                with self.subTest(module=module, value=value):
                    result = self.run_code(f"import {module}", module, value)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("ImproperlyConfigured", result.stderr)
                    self.assertIn("ORG_SITE_BASE_DOMAIN", result.stderr)

import importlib
from types import ModuleType

from django.test import SimpleTestCase

from events.tests._internal_client_orm import (
    _CALLSITE_MODULES,
    _CLIENT_MODULES,
    _PATCH_MAP,
    DiscordTestMixin,
    _owner,
)
from events.tests.test_discord_integration import _PATCH_MODULES


class InternalClientOrmHarnessTests(SimpleTestCase):
    def test_patch_map_routes_each_name_to_one_owner(self) -> None:
        for name in _PATCH_MAP:
            with self.subTest(name=name):
                self.assertIn(_owner(name), _CLIENT_MODULES)

    def test_patches_restore_originals(self) -> None:
        modules: list[ModuleType] = [
            *_CLIENT_MODULES,
            *(importlib.import_module(p) for p in _CALLSITE_MODULES),
        ]
        originals = {
            (m.__name__, n): (m, getattr(m, n))
            for m in modules
            for n in _PATCH_MAP
            if hasattr(m, n)
        }

        class Probe(DiscordTestMixin, SimpleTestCase):
            def runTest(self) -> None:
                pass

        probe = Probe()
        probe.setUp()
        try:
            self.assertTrue(probe._patches)
            self.assertTrue(
                any(getattr(m, n) is not fn for (_, n), (m, fn) in originals.items())
            )
        finally:
            probe.doCleanups()
        for (mod_name, n), (m, fn) in originals.items():
            with self.subTest(module=mod_name, name=n):
                self.assertIs(getattr(m, n), fn)

    def test_integration_patch_modules_import(self) -> None:
        for path in _PATCH_MODULES:
            with self.subTest(path=path):
                importlib.import_module(path)

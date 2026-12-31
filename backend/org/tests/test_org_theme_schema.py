import json
import subprocess
import sys
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase
from pydantic import ValidationError

from org.theme import schemas
from org.theme.schemas import (
    RETIRED_VALUES,
    OrgThemeConfig,
    OrgThemeFields,
    OrgThemeUpdate,
    parse_stored_theme,
)

BACKEND_DIR = Path(__file__).resolve().parents[2]

# Every value ever released. Add to it, never remove: a value the schema no longer
# accepts must be mapped in RETIRED_VALUES.
RELEASED_VALUES: dict[str, tuple[str, ...]] = {
    "base": ("neon", "slate", "aegis", "tidal"),
    "radius": ("square", "small", "medium", "large", "round"),
    "heading_font": ("system", "inter", "sofia-sans-extra-condensed", "nunito"),
}

BAD_COLORS: tuple[object, ...] = (
    "#1a2b3c\n",
    "\n#1a2b3c",
    " #1a2b3c",
    "1a2b3c",
    "#abc",
    "#1a2b3c4d",
    "red",
    "#1a2b3c;}",
    "url(x)",
    "",
    0x1A2B3C,
)


class OrgThemeSchemaTest(SimpleTestCase):
    def test_colors_are_lowercased(self) -> None:
        theme = OrgThemeUpdate.model_validate(
            {
                "base": "slate",
                "primary": "#1A2B3C",
                "accent": "#ABCDEF",
                "background_tint": "#00FF00",
            }
        )
        self.assertEqual(theme.primary, "#1a2b3c")
        self.assertEqual(theme.accent, "#abcdef")
        self.assertEqual(theme.background_tint, "#00ff00")

    def test_bad_colors_rejected(self) -> None:
        for field in ("primary", "accent", "background_tint"):
            for value in BAD_COLORS:
                with self.subTest(field=field, value=value):
                    with self.assertRaises(ValidationError):
                        OrgThemeUpdate.model_validate({"base": "slate", field: value})

    def test_overrides_default_to_none_and_base_is_required(self) -> None:
        self.assertEqual(
            OrgThemeUpdate.model_validate({"base": "aegis"}).model_dump(),
            {
                "base": "aegis",
                "primary": None,
                "accent": None,
                "background_tint": None,
                "radius": None,
                "heading_font": None,
            },
        )
        with self.assertRaises(ValidationError):
            OrgThemeUpdate.model_validate({"primary": "#1a2b3c"})

    def test_unknown_key(self) -> None:
        body = {"base": "tidal", "primary": "#1a2b3c", "css": "body{}"}
        with self.assertRaises(ValidationError):
            OrgThemeUpdate.model_validate(body)
        stored = OrgThemeConfig.model_validate(body).model_dump()
        self.assertNotIn("css", stored)
        self.assertEqual((stored["base"], stored["primary"]), ("tidal", "#1a2b3c"))


class RetiredValuesTest(SimpleTestCase):
    def test_every_released_value_still_reads(self) -> None:
        for field, values in RELEASED_VALUES.items():
            for value in values:
                with self.subTest(field=field, value=value):
                    theme = parse_stored_theme({"base": "neon", field: value})
                    retired = RETIRED_VALUES.get(field, {})
                    self.assertEqual(getattr(theme, field), retired.get(value, value))

    def test_every_accepted_value_is_recorded_as_released(self) -> None:
        properties = OrgThemeFields.model_json_schema()["properties"]
        for field, values in RELEASED_VALUES.items():
            spec = properties[field]
            options = [spec, *spec.get("anyOf", [])]
            accepted = {v for option in options for v in option.get("enum", [])}
            with self.subTest(field=field):
                self.assertTrue(accepted)
                self.assertLessEqual(accepted, set(values))

    def test_retired_values_are_mapped_on_read_only(self) -> None:
        stored = {
            "base": "old-base",
            "primary": "#1a2b3c",
            "accent": None,
            "background_tint": None,
            "radius": "old-radius",
            "heading_font": "old-font",
        }
        retired = {
            "base": {"old-base": "slate"},
            "radius": {"old-radius": "small"},
            "heading_font": {"old-font": None},
        }
        with mock.patch.object(schemas, "RETIRED_VALUES", retired):
            theme = parse_stored_theme(stored)
            for field in retired:
                with self.subTest(field=field), self.assertRaises(ValidationError):
                    OrgThemeUpdate.model_validate(
                        {"base": "neon", field: stored[field]}
                    )
        self.assertEqual(
            theme.model_dump(),
            {
                "base": "slate",
                "primary": "#1a2b3c",
                "accent": None,
                "background_tint": None,
                "radius": "small",
                "heading_font": None,
            },
        )

    def test_stored_json_of_the_wrong_shape_is_a_validation_error(self) -> None:
        for stored in (None, [], "neon", {}, {"base": ["neon"]}, {"base": {}}):
            with self.subTest(stored=stored), self.assertRaises(ValidationError):
                parse_stored_theme(stored)


class ExporterTest(SimpleTestCase):
    def test_script_runs_isolated(self) -> None:
        proc = subprocess.run(
            [sys.executable, "-I", str(BACKEND_DIR / "org/theme/export_schema.py")],
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        defs = json.loads(proc.stdout)["schema"]["$defs"]
        self.assertLessEqual(
            {"OrgThemeUpdate", "OrgThemeConfig", "OrgThemeResponse"}, set(defs)
        )

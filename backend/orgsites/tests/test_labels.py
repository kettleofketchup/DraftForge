from django.test import SimpleTestCase

from orgsites.labels import (
    LABEL_MAX,
    LABEL_MIN,
    RESERVED,
    LabelError,
    check_reserved,
    normalize_label,
)


class NormalizeLabelTests(SimpleTestCase):
    def test_accepts_valid_labels(self) -> None:
        cases = {
            "abc": "abc",
            "riverside-2": "riverside-2",
            "a" * 30: "a" * 30,
            " Riverside ": "riverside",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(normalize_label(raw), expected)

    def test_refuses_malformed_labels(self) -> None:
        for raw in (
            "ab",
            "a" * 31,
            "-abc",
            "abc-",
            "a_b",
            "münchen",
            "123",
            "xn--abc",
            "ab--cd",
            "riverside.df.events",
            "https://riverside.df.events/",
            "",
        ):
            with self.subTest(raw=raw), self.assertRaises(LabelError) as ctx:
                normalize_label(raw)
            self.assertEqual(ctx.exception.code, "invalid_label")
            self.assertTrue(ctx.exception.detail)


class ReservedLabelTests(SimpleTestCase):
    def assertReserved(self, label: str) -> None:
        with self.assertRaises(LabelError) as ctx:
            check_reserved(normalize_label(label))
        self.assertEqual(ctx.exception.code, "reserved_label")

    def test_every_listed_name_is_reserved(self) -> None:
        self.assertIn("www", RESERVED)
        self.assertIn("autodiscover", RESERVED)
        for label in sorted(RESERVED):
            if LABEL_MIN <= len(label) <= LABEL_MAX:
                with self.subTest(label=label):
                    self.assertReserved(label)

    def test_reserved_patterns(self) -> None:
        for label in ("pr-12", "preview-x", "staging-x", "test-x", "s12"):
            with self.subTest(label=label):
                self.assertReserved(label)

    def test_near_misses_are_allowed(self) -> None:
        for label in ("s4a", "riverside", "pr-team", "previews", "testers"):
            with self.subTest(label=label):
                check_reserved(normalize_label(label))

import unittest
from copy import deepcopy
from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

from oregon_permits.classify import classify_permit
from oregon_permits.collectors.hermiston import HermistonCollector, restore_reported_units


def blank_page(entries):
    return "\n".join((
        "CITY OF HERMISTON BUILDING DEPARTMENT",
        "Structural Permits Issued",
        "10/1/2026 00:00:00 - 10/31/2026 23:59:59",
        *entries,
    ))


def entry(number, use="Single Family Dwelling", work="New", desc="3-BEDROOM SFD WITH ATTACHED GARAGE", issue="10/28/26"):
    return (
        f"Permit: {number}\n"
        "Site Addr: 1 DEMO WAY, HERMISTON    Valuation: $250,001.10\n"
        f"Parcel No: TEST    Date Issued: {issue}\n"
        f"Type of Work: {work}     Category of Construction: {use}     Sq Footage: 1,200\n"
        f"Work Desc: {desc}\n"
        "CCB 123456: DEMO COMPANY\n11 PRIVATE EXAMPLE ST\n000-000-0000\n"
    )


class HermistonTests(unittest.TestCase):
    def setUp(self):
        self.c = HermistonCollector()
        self.month = date(2026, 10, 1)

    def parse(self, rows, today=date(2026, 11, 26), month=None):
        page = SimpleNamespace(extract_text=lambda **_: blank_page(rows))
        with patch("oregon_permits.collectors.hermiston.PdfReader", return_value=SimpleNamespace(pages=[page])):
            return self.c._parse(b"%PDF-fake", "https://www.hermiston.gov/sample.pdf", month or self.month, today)

    def test_typed_apartment_units_are_specific_to_one_issued_permit(self):
        title = '3 STORY APARTMENT COMPLEX- 12 Type "G" UNITS'
        descriptions = (title, '3-STORY APARTMENT COMPLEX BUILDING', title + ' AND 6 TYPE "H" UNITS',
                        '3 STORY APARTMENT COMPLEX- TYPE "G" UNITS', '12 TYPE "G" UNITS ACROSS TWO APARTMENTS')
        rows, _ = self.parse([entry(f"407-26-{index:06d}-STR", "Multi-family", desc=description)
                              for index, description in enumerate(descriptions, 1)])
        self.assertEqual([r.units for r in rows], [12, None, None, None, None])
        current = rows[0]
        for change in ("address", "source_url", "permit_number", "issued_date", "project_name", "digest", "valid"):
            stored = deepcopy(current)
            stored.units = None
            if change == "digest":
                stored.raw["report_sha256"] = "1" * 64
            elif change != "valid":
                setattr(stored, change, "changed")
            before = stored.to_dict()
            restore_reported_units(stored, current)
            if change == "valid":
                before.update(units=12)
            self.assertEqual(before, stored.to_dict())
        stored.units = 11
        restore_reported_units(stored, current)
        self.assertEqual(stored.units, 11)

    def test_primary_only_and_ccb_role_not_assigned(self):
        rows, newest = self.parse([
            entry("407-26-000100-DWL"),
            entry("407-26-000101-FIRE", "Multi-family", issue="10/31/26"),
            entry("407-26-000102-DWL", work="Alteration"),
            entry("407-26-000103-DWL", desc="NEW STAND-ALONE COVERED PATIO"),
            entry("407-26-000104-STR", "Commercial"),
        ])
        self.assertEqual(newest, date(2026, 10, 31))
        self.assertEqual(len(rows), 1)
        row = classify_permit(rows[0])
        self.assertEqual(row.classification, "SINGLE_FAMILY")
        self.assertEqual(row.source_url, "https://www.hermiston.gov/sample.pdf#page=1")
        self.assertTrue(row.qualifies)
        self.assertIsNone(row.contractor)
        self.assertEqual(row.raw["contractor_role"], "unverified")
        self.assertTrue(row.raw["ccb_entry_present"])
        self.assertNotIn("DEMO COMPANY", str(row.to_dict()))

    def test_new_primary_multifamily_and_commercial_only(self):
        rows, _ = self.parse([
            entry("407-26-000290-STR", use="Multi-family", desc="12 UNIT 3-STORY MULTI FAMILY COMPLEX"),
            entry("407-26-000293-STR", use="Multi-family", desc="3 STORY 12 UNIT APARTMENT BUILDING"),
            entry("407-26-000609-STR", use="Commercial", desc="New industrial warehouse building with 4 loading dock bays"),
            entry("407-26-001077-STR", use="Commercial", desc="TEMPORARY SALES OFFICE- 180 DAYS"),
            entry("407-26-000523-FIRE", use="Multi-family", desc="Stand Alone Fire Sprinkler System"),
            entry("407-26-000901-STR", use="Commercial", work="Alteration", desc="New partitions in existing warehouse building"),
        ])
        self.assertEqual([row.permit_number for row in rows],
                         ["407-26-000290-STR", "407-26-000293-STR", "407-26-000609-STR"])
        self.assertEqual([row.units for row in rows], [12, 12, None])
        self.assertEqual([classify_permit(row).classification for row in rows],
                         ["MULTIFAMILY", "MULTIFAMILY", "COMMERCIAL"])
        self.assertTrue(all(row.status == "Issued" and row.qualifies and row.contractor is None for row in rows))

    def test_future_issue_and_month_mismatch_fail_closed(self):
        with self.assertRaisesRegex(RuntimeError, "future issue date"):
            self.parse([entry("407-26-000100-DWL")], today=date(2026, 10, 25))
        with self.assertRaisesRegex(RuntimeError, "month could not be verified"):
            self.parse([entry("407-26-000100-DWL")], month=date(2026, 9, 1))

    def test_empty_or_changed_layout_fails_closed(self):
        with self.assertRaisesRegex(RuntimeError, "no dated permit blocks"):
            self.parse([])
        with self.assertRaisesRegex(RuntimeError, "unrecognized permit layout"):
            self.parse(["Permit: broken !"])

    def test_official_links_only(self):
        base = self.c.source_url
        self.assertIsNone(self.c._official_url(base, "https://fake.example/commdev/page/2026", "/commdev/page/"))
        self.assertIsNone(self.c._official_url(base, "https://www.hermiston.gov.evil.test/commdev/page/2026", "/commdev/page/"))
        self.assertIsNone(self.c._official_url(base, "http://www.hermiston.gov/commdev/page/2026", "/commdev/page/"))
        self.assertEqual(self.c._official_url(base, "/commdev/page/2026", "/commdev/page/"), "https://www.hermiston.gov/commdev/page/2026")

    def test_dedup_preserves_newer_report_and_rejects_identity_conflict(self):
        rows, newest = self.parse([entry("407-26-000100-DWL")])
        other, _ = self.parse([entry("407-26-000100-DWL")])
        other[0].source_url = "older"
        docs = [(date(2026, 10, 1), "new"), (date(2026, 9, 1), "old")]
        with patch.object(self.c, "_reports", return_value=docs), patch.object(self.c, "_get", return_value=SimpleNamespace(content=b"")):
            with patch.object(self.c, "_parse", side_effect=[(rows, newest), (other, newest)]):
                result = self.c.collect(session=object(), today=date(2026, 11, 26))
                self.assertEqual(result.permits, rows)
                self.assertNotEqual(result.permits[0].source_url, "older")
            other[0].address = "Different address"
            with patch.object(self.c, "_parse", side_effect=[(rows, newest), (other, newest)]):
                with self.assertRaisesRegex(RuntimeError, "Conflicting Hermiston"):
                    self.c.collect(session=object(), today=date(2026, 11, 26))

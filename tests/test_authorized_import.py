from datetime import date
from io import BytesIO
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from oregon_permits.authorized_import import _archive, preview
from oregon_permits.models import Permit


HEADER = b"Issuing authority,Permit ID,Issue Date,Open Date,Work type,Use,Site,Scope,Status,Applicant Email\n"
ROW = b"Baker City,124-26-000942-STR,2026-11-18,2026-10-08,New commercial building,Commercial,123 Sample St,New commercial shell,Issued,synthetic@example.invalid\n"
TODAY = date(2026, 12, 11)


def manifest(data, **options):
    result = {
        "agency": "Synthetic fixture for City of Baker City issued structural report",
        "geographic_scope": "City of Baker City only", "period_start": "2026-11-01", "period_end": "2026-11-30",
        "delivered_at": "2026-12-11T08:00:00-07:00", "delivery_reference": "synthetic fixture",
        "access_conditions": "test only", "evidence_url": "https://www.bakercity.com/",
        "date_basis": "original_official_issue", "layout": "csv", "sha256": hashlib.sha256(data).hexdigest(),
        "expected_rows": 1, "issuers": {"Baker City": "Baker City"}, "issued_statuses": ["Issued"],
        "columns": {"issuer": "Issuing authority", "permit_number": "Permit ID", "issued_date": "Issue Date",
                    "opened_date": "Open Date", "permit_type": "Work type",
                    "building_use": "Use", "address": "Site", "description": "Scope", "status": "Status"},
    }
    result.update(options)
    return result


def xlsx(number="00012"):
    sheet_ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel_ns = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    values = ["Permit ID", "Issue Date", "Type", "Site", "Description"]
    header = "".join(f'<c r="{col}1" t="inlineStr"><is><t>{value}</t></is></c>' for col, value in zip("ABCDE", values))
    serial = (date(2026, 11, 18) - date(1904, 1, 1)).days
    sheet = f"""<worksheet xmlns="{sheet_ns}"><sheetData>
        <row r="1">{header}</row><row r="2">
        <c r="A2" t="s"><v>0</v></c><c r="B2"><v>{serial}</v></c>
        <c r="C2" t="inlineStr"><is><t>Structural</t></is></c>
        <c r="D2" t="inlineStr"><is><t>123 Sample St</t></is></c>
        <c r="E2" t="inlineStr"><is><t>New detached dwelling</t></is></c></row></sheetData></worksheet>"""
    buffer = BytesIO()
    with ZipFile(buffer, "w") as workbook:
        workbook.writestr("xl/workbook.xml", f'<workbook xmlns="{sheet_ns}" xmlns:r="{rel_ns}"><workbookPr date1904="1"/>'
                          '<sheets><sheet name="Issued" sheetId="1" r:id="rId7"/></sheets></workbook>')
        workbook.writestr("xl/_rels/workbook.xml.rels", '<Relationships><Relationship Id="rId7" '
                          'Target="/xl/worksheets/report.xml"/></Relationships>')
        workbook.writestr("xl/worksheets/report.xml", sheet)
        workbook.writestr("xl/sharedStrings.xml", f'<sst xmlns="{sheet_ns}"><si><t>{number}</t></si></sst>')
    return buffer.getvalue()


class AuthorizedImportTest(unittest.TestCase):
    def test_issuer_codes_check_both_directions_without_assigning_an_agency(self):
        for code, city in (("124", "Baker City"), ("489", "La Grande"), ("653", "Ontario"), ("673", "Pendleton")):
            with self.subTest(city=city):
                valid = ROW.replace(b"124-", code.encode() + b"-").replace(b"Baker City,", b"City,")
                other_code = valid.replace(code.encode() + b"-26-", b"879-26-").replace(b"-STR", b"-dwl")
                other_issuer = valid.replace(b"City,", b"County,")
                data = HEADER + valid + other_code + other_issuer
                profile = manifest(data, issuers={"City": city, "County": "Umatilla County"}, expected_rows=3)
                out = preview(data, profile, {}, TODAY)
                self.assertEqual([p["jurisdiction"] for p in out["additions"]], [city])
                self.assertEqual(out["rejected"], [
                    {"row": n, "reason": "permit code conflicts with verified issuer"} for n in (3, 4)
                ])
                saved = Permit.from_dict(out["additions"][0])
                replay = preview(data, profile, {saved.key: saved}, TODAY)
                self.assertEqual(replay["unchanged_ids"], [saved.key])
                self.assertEqual(list(replay["record_evidence"]), [saved.key])
                self.assertEqual((replay["additions"], replay["corrections"]), ([], []))
                self.assertEqual(replay["rejected"], out["rejected"])

    def test_countywide_programs_preserve_the_verified_service_area(self):
        for code, county in (("124", "Baker County"), ("489", "Union County")):
            with self.subTest(county=county):
                data = HEADER + ROW.replace(b"124-", code.encode() + b"-").replace(b"Baker City,", b"Area,")
                out = preview(data, manifest(data, issuers={"Area": county}), {}, TODAY)
                self.assertEqual(out["rejected"], [])
                self.assertEqual([p["jurisdiction"] for p in out["additions"]], [county])
                for other in ("489" if code == "124" else "124", "879"):
                    wrong = data.replace(code.encode() + b"-26-", other.encode() + b"-26-")
                    result = preview(wrong, manifest(wrong, issuers={"Area": county}), {}, TODAY)
                    self.assertEqual((len(result["rejected"]), result["additions"]), (1, []))

    def test_fixed_issuer_conflict_and_unrelated_issuer(self):
        data = xlsx("879-26-000001-DWL")
        profile = manifest(data, layout="xlsx", sheet="Issued", issuers=None,
                           fixed_issuer="Pendleton", issued_only=True,
                           columns={"permit_number": "Permit ID", "issued_date": "Issue Date",
                                    "permit_type": "Type", "address": "Site", "description": "Description"})
        out = preview(data, profile, {}, TODAY)
        self.assertEqual(out["rejected"], [{"row": 2, "reason": "permit code conflicts with verified issuer"}])
        self.assertEqual((out["additions"], out["corrections"], out["record_evidence"]), ([], [], {}))
        alias = preview(data, {**profile, "fixed_issuer": " pendleton "}, {}, TODAY)
        self.assertEqual(alias["rejected"], out["rejected"])
        other = preview(data, {**profile, "fixed_issuer": "Umatilla County"}, {}, TODAY)
        self.assertEqual([p["jurisdiction"] for p in other["additions"]], ["Umatilla County"])

    def test_new_work_is_not_always_a_new_building(self):
        # Synthetic mixed register. All seven rows are issued and reviewed.
        # Only three authorize a primary building.
        data = (
            b"Permit ID,Issue Date,Type,Work,Use,Site,Scope\n"
            b"T1-STR,2026-11-02,Commercial Structural,New,Commercial,1 Example St,Signs\n"
            b"T2-STR,2026-11-03,Residential Structural,New,Single Family Dwelling,2 Example St,"
            b"Convert AGE permit EXAMPLE-AGE to a temporary hardship dwelling - Example Lot\n"
            b"T3-FIRE,2026-11-04,Fire,New,Commercial,3 Example St,Install system for new warehouse\n"
            b"T4-FIRE,2026-11-05,Commercial Structural,New,Commercial,4 Example St,Office sprinklers\n"
            b"T5-STR,2026-11-06,Residential Structural,New,Single Family Dwelling,5 Example St,New SFD\n"
            b"T6-STR,2026-11-07,Commercial Structural,New,Commercial,6 Example St,New office with signs\n"
            b"T7-STR,2026-11-08,Commercial Structural,New,Commercial,7 Example St,New fire station\n"
        )
        profile = manifest(data, expected_rows=7, issuers={}, fixed_issuer="Baker City",
                           issued_only=True, columns={
                               "permit_number": "Permit ID", "issued_date": "Issue Date", "permit_type": "Type",
                               "work_type": "Work", "building_use": "Use", "address": "Site", "description": "Scope",
                           })
        out = preview(data, profile, {}, TODAY)
        self.assertEqual((out["inspected"], len(out["additions"]), out["rejected"]), (7, 7, []))
        permits = [Permit.from_dict(row) for row in out["additions"]]
        self.assertEqual({r.permit_number: r.classification for r in permits if r.qualifies}, {
            "T5-STR": "SINGLE_FAMILY", "T6-STR": "COMMERCIAL", "T7-STR": "COMMERCIAL",
        })
        self.assertTrue(all(r.classification == "OTHER" and r.score == 0 for r in permits if not r.qualifies))
        replay = preview(data, profile, {r.key: r for r in permits}, TODAY)
        self.assertCountEqual(replay["unchanged_ids"], [r.key for r in permits])
        self.assertEqual((replay["additions"], replay["corrections"]), ([], []))

    def test_issuance_window_replay_and_roles(self):
        data = HEADER + ROW + ROW
        profile = manifest(data, expected_rows=2)
        out = preview(data, profile, {}, TODAY)
        self.assertEqual((out["duplicate_rows"], out["inspected"]), (1, 2))
        permit = Permit.from_dict(out["additions"][0])
        self.assertEqual((permit.issued_date, permit.raw["application_open_date"]), ("2026-11-18", "2026-10-08"))
        self.assertEqual(permit.classification, "COMMERCIAL")
        self.assertIsNone(permit.contractor)
        self.assertEqual(out["record_evidence"][permit.key], {"file_sha256": profile["sha256"], "row": 2})
        self.assertNotIn("example.invalid", str(out))
        replay = preview(data, profile, {permit.key: permit}, TODAY)
        self.assertEqual(replay["additions"], [])
        self.assertEqual(replay["unchanged_ids"], [permit.key])
        self.assertEqual(replay["corrections"], [])

    def test_proposed_correction_and_rejected_rows_preserve_existing(self):
        data = HEADER + ROW
        permit = Permit.from_dict(preview(data, manifest(data), {}, TODAY)["additions"][0])
        permit.issued_date = "2026-11-17"
        wrong_issuer = ROW.replace(b"Baker City,", b"Baker County,")
        wrong_date = ROW.replace(b"2026-11-18", b"bad-private-value")
        invalid_status = ROW.replace(b",Issued,", b",In Review,")
        data += wrong_issuer + wrong_date + invalid_status
        out = preview(data, manifest(data, expected_rows=4), {permit.key: permit}, TODAY)
        self.assertEqual(permit.issued_date, "2026-11-17")
        self.assertEqual(out["corrections"][0]["changes"]["issued_date"],
                         {"previous": "2026-11-17", "proposed": "2026-11-18"})
        self.assertEqual(len(out["rejected"]), 3)
        self.assertNotIn("bad-private-value", str(out))

    def test_public_evidence_and_unknown_status(self):
        data = HEADER + ROW
        profile = manifest(data)
        permit = Permit.from_dict(preview(data, profile, {}, TODAY)["additions"][0])
        permit.status = "Closed"
        profile["columns"].pop("status")
        profile["issued_only"] = True
        result = preview(data, profile, {permit.key: permit}, TODAY)
        self.assertEqual(result["unchanged_ids"], [permit.key])
        self.assertEqual(result["corrections"], [])
        self.assertIsNone(preview(data, profile, {}, TODAY)["additions"][0]["status"])
        with self.assertRaisesRegex(ValueError, "without credentials, a query or a fragment"):
            preview(data, {**profile, "evidence_url": "https://www.bakercity.com/?access_token=fixture"}, {}, TODAY)
        with self.assertRaisesRegex(ValueError, "JSON object"):
            preview(data, [], {}, TODAY)

    def test_count_hash_and_conflicting_duplicate(self):
        data = HEADER + ROW + ROW.replace(b"Sample St", b"Other St")
        out = preview(data, manifest(data, expected_rows=2), {}, TODAY)
        self.assertEqual((len(out["additions"]), len(out["rejected"])), (0, 1))
        with self.assertRaisesRegex(ValueError, "should have 1"):
            preview(data, manifest(data), {}, TODAY)
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            preview(data, manifest(HEADER + ROW), {}, TODAY)

    def test_xlsx_sheet_date_epoch_and_leading_zero_id(self):
        data = xlsx()
        out = preview(data, manifest(data, layout="xlsx", sheet="Issued", issuers=None,
                                     fixed_issuer="Baker City", issued_only=True,
                                     columns={"permit_number": "Permit ID", "issued_date": "Issue Date", "permit_type": "Type",
                                              "address": "Site", "description": "Description"}), {}, TODAY)
        permit = out["additions"][0]
        self.assertEqual((permit["permit_number"], permit["issued_date"]), ("00012", "2026-11-18"))
        self.assertEqual(out["record_evidence"][Permit.from_dict(permit).key],
                         {"file_sha256": hashlib.sha256(data).hexdigest(), "row": 2, "sheet": "Issued"})

    def test_pdf_dispatch_preserves_month_and_page(self):
        data = b"%PDF-test-bytes"
        profile = manifest(data, layout="malheur-monthly-pdf", fixed_issuer="Malheur County", issuers=None, columns=None)
        permit = Permit("OR", "Malheur County", "541-26-000001-STR", "2026-11-01",
                        source_url=profile["evidence_url"] + "#page=2", raw={"source_page": 2}, status="Issued")
        with patch("oregon_permits.collectors.malheur.MalheurCollector._parse", return_value=([permit], 1, TODAY)) as parse:
            out = preview(data, profile, {}, TODAY)
        parse.assert_called_once_with(data, profile["evidence_url"], date(2026, 11, 1))
        self.assertTrue(out["additions"][0]["source_url"].endswith("#page=2"))
        self.assertIsNone(out["additions"][0]["status"])
        self.assertEqual(out["record_evidence"][permit.key], {"file_sha256": profile["sha256"], "page": 2})
        with self.assertRaisesRegex(ValueError, "specific to Malheur"):
            preview(data, {**profile, "fixed_issuer": "Ontario"}, {}, TODAY)

    def test_private_evidence_archive_is_replay_safe(self):
        data = HEADER + ROW
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            profile = manifest(data)
            _archive(folder, profile, data)
            _archive(folder, profile, data)
            self.assertEqual(len(list(folder.iterdir())), 2)
            self.assertEqual(next(folder.glob("*.csv")).read_bytes(), data)

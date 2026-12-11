import csv
from datetime import date
from html import escape
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from xml.etree import ElementTree as ET

from oregon_permits import pipeline
from oregon_permits.classify import classify_permit
from oregon_permits.collectors.base import CollectionResult
from oregon_permits.collectors.deschutes_county import DeschutesCountyCollector
from oregon_permits.models import Permit
from oregon_permits.storage import load_permits, save_permits


COUNTY = "Deschutes County"
EARLY = "247-26-001733-DWL"
RECENT = "247-26-004552-DWL"
REDMOND = "711-26-001988-DWL"
ADU = "247-26-001409-DWL"
AS_OF = date(2026, 12, 5)
START = date(2026, 11, 6)
MID = date(2026, 11, 20)
SECOND_START = date(2026, 11, 21)
EARLY_DATE = date(2026, 11, 10)
RECENT_DATE = date(2026, 12, 3)
EARLY_ADDRESS = "1 SAMPLE STREET BEND, OR 97703"
LATE_ADDRESS = "2 SAMPLE LANE SISTERS, OR 97759"
FIELDS = ("jurisdiction", "permitID", "situs", "workClass", "buildingClass", "buildingUse",
          "contractorName", "status", "valuation", "issueDate")
HEADERS = ("Issue Date", "Jurisdiction", "Permit ID", "Permit Type", "Name",
           "MapTaxLot", "Situs Address", "Status")


def record(permit, *, issuer=COUNTY, issued=EARLY_DATE, site=EARLY_ADDRESS,
           description="NSFD W/ ATTACHED GARAGE", work_class="New - Single Family Dwelling"):
    return (issuer, permit, site, work_class, "Residential",
            description, "Official reported contractor", "Permit Issued", "100000.00", issued)


def response(records, start, end, sort_page=""):
    html = "".join(f"<th>{escape(v)}</th>" for v in HEADERS)
    html = f"<table><tr>{html}</tr>"
    for issuer, number, site, _, _, _, _, status, _, issued in records:
        values = (
            issued.strftime("%m-%d-%Y"), issuer, number, "1 & 2 Fam Dwelling (New Only)",
            "", "", site, status,
        )
        cells = "".join(f"<td>{escape(v)}</td>" for v in values)
        html += f"<tr>{cells}</tr>"
    url = f"/CDDPermits/Building/Export?startDate={start}&amp;endDate={end}&amp;fileExt=csv"
    html += f'</table><a href="{url}">Comma Delimited</a>{sort_page}'
    return SimpleNamespace(url=DeschutesCountyCollector.source_url, content=html.encode())


def native_csv(*records):
    content = StringIO(newline="")
    writer = csv.writer(content)
    writer.writerow(FIELDS)
    writer.writerows((*row[:-1], row[-1].strftime("%m/%d/%Y")) for row in records)
    return SimpleNamespace(content=content.getvalue().encode())


class DeschutesCountyTests(unittest.TestCase):
    def test_two_windows_require_issuer_name_prefix_and_primary_new_work(self):
        collector = DeschutesCountyCollector()
        early = record(EARLY)
        recent = record(RECENT, issued=RECENT_DATE, site=LATE_ADDRESS)
        adu = record(ADU, description="NEW ADU W/ ATTACHED GARAGE")
        redmond = record(REDMOND, issuer="Redmond")
        wrong_county_prefix = record("711-26-001999-DWL")
        wrong_issuer_label = record("247-26-005999-DWL", issuer="Bend")
        first = [early, redmond, wrong_county_prefix]
        next_page = [adu, wrong_issuer_label]
        calls = [
            response(first, START, MID, '<a href="?page=2">Last</a>'),
            response(next_page, START, MID),
            native_csv(*first, *next_page),
            response([recent], SECOND_START, AS_OF),
            native_csv(recent),
        ]
        with patch.object(collector, "_get", side_effect=calls) as get:
            result = collector.collect(object(), AS_OF)

        self.assertEqual(result.source, COUNTY)
        self.assertIn("Sisters and La Pine", result.note)
        self.assertIn("independent of postal city", result.note)
        self.assertEqual(
            [(p.key, p.issued_date, p.address) for p in result.permits],
            [
                ("OR|deschutes county|247-26-004552-dwl", "2026-12-03", LATE_ADDRESS),
                ("OR|deschutes county|247-26-001733-dwl", "2026-11-10", EARLY_ADDRESS),
            ],
        )
        self.assertTrue(all(p.raw["issuing_agency_code"] == "247" for p in result.permits))
        table_calls = [parse_qs(urlsplit(c.args[1]).query) for c in get.call_args_list
                       if c.args[2] == "/CDDPermits/"]
        self.assertEqual(table_calls[0]["StartDate"], ["2026-11-06"])
        self.assertEqual(table_calls[1]["page"], ["2"])
        self.assertEqual(table_calls[2]["StartDate"], ["2026-11-21"])

    def test_reconciliation_fails_on_missing_or_different_county_issue_date(self):
        collector = DeschutesCountyCollector()
        early = record(EARLY)
        for export, message in (
            (native_csv(), "identities disagree"),
            (native_csv(record(EARLY, issued=date(2026, 11, 11))), "permit facts disagree"),
        ):
            with self.subTest(message=message), patch.object(
                collector, "_get", side_effect=[response([early], START, MID), export],
            ):
                with self.assertRaisesRegex(RuntimeError, message):
                    collector._evidence(object(), START, MID)

    def test_townhouse_class_keeps_two_sisters_jobs_under_county_issuer(self):
        townhouses = [record(EARLY, site="11 SAMPLE STREET SISTERS, OR 97759",
                             work_class="New - Townhouse", description="LOT 1 - ZERO LOT LINE DWL/TOWNHOUSE"),
                     record(RECENT, site="12 SAMPLE STREET SISTERS, OR 97759",
                             work_class="New - Townhouse", description="LOT 2 - ZERO LOT LINE DWL/TOWNHOUSE")]
        excluded = record(ADU, work_class="New - Townhouse", description="GARAGE ONLY FOR EXISTING TOWNHOUSE")
        inputs = townhouses + [excluded]
        collector = DeschutesCountyCollector()
        with patch.object(collector, "_get", side_effect=[response(inputs, START, MID), native_csv(*inputs)]):
            rows, _ = collector._evidence(object(), START, MID)
        self.assertEqual({row.permit_number for row in rows}, {EARLY, RECENT})
        self.assertTrue(all(row.jurisdiction == COUNTY and row.units is None and
                            classify_permit(row).classification == "MULTIFAMILY" for row in rows))

    def test_failed_refresh_preserves_county_records_and_distinct_city_ids(self):
        collector = DeschutesCountyCollector()
        recent = record(RECENT, issued=RECENT_DATE, site=LATE_ADDRESS)
        with patch.object(collector, "_get", side_effect=[
            response([recent], SECOND_START, AS_OF), native_csv(recent),
        ]):
            rows, _ = collector._evidence(object(), SECOND_START, AS_OF)
        accepted = CollectionResult(COUNTY, rows, collector.source_url)
        existing = [
            Permit("OR", "Bend", "BLDG2026-00101", "2026-12-04"),
            Permit("OR", "Redmond", REDMOND, "2026-12-04"),
        ]
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            data = root / "data" / "permits.json"
            save_permits(data, existing, "2026-12-04T00:00:00+00:00")
            with patch.object(pipeline, "COLLECTORS", [collector]):
                with patch.object(collector, "collect", return_value=accepted):
                    first = pipeline.run(root)["sources"][0]
                before = load_permits(data)
                with patch.object(collector, "collect", side_effect=TimeoutError("county timeout")):
                    second = pipeline.run(root)["sources"][0]

            after = load_permits(data)
            self.assertEqual(set(after), {p.key for p in existing + rows})
            self.assertEqual({k: p.to_dict() for k, p in before.items()},
                             {k: p.to_dict() for k, p in after.items()})
            self.assertEqual(second["technical_status"], "error")
            self.assertEqual(second["cached_records"], 1)
            self.assertEqual(second["last_success_at"], first["last_success_at"])
            self.assertEqual(second["newest_permit_date"], "2026-12-03")

            outputs = root / "public" / "data"
            view = json.loads((outputs / "scout-deschutes-county.json").read_text(encoding="utf-8"))
            csv_view = (outputs / "scout-deschutes-county.csv").read_text(encoding="utf-8")
            self.assertEqual(view["issuer"], COUNTY)
            self.assertEqual([(p["key"], p["issued_date"]) for p in view["permits"]],
                             [(rows[0].key, "2026-12-03")])
            self.assertEqual([(p["key"], p["issued_date"]) for p in csv.DictReader(StringIO(csv_view))],
                             [(rows[0].key, "2026-12-03")])
            rss = root / "public" / "feeds" / "single-family.xml"
            self.assertIn(rows[0].key, {e.text for e in ET.parse(rss).findall(".//guid")})

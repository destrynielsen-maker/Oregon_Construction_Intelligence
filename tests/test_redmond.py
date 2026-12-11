import csv
from datetime import date
from io import StringIO
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from oregon_permits.classify import classify_permit
from oregon_permits.collectors.redmond import RedmondCollector


ADDRESS = "100 PUBLIC WAY REDMOND, OR 97756"
HOME = "711-26-001774-DWL"
ADU = "711-26-001775-DWL"
DUPLEX = "711-26-001988-DWL"
COUNTY = "247-26-001988-DWL"
EXPORT = "/CDDPermits/Building/Export?startDate=2026-11-06&amp;endDate=2026-11-20&amp;fileExt=csv"
FIELDS = ("jurisdiction", "permitID", "situs", "workClass", "buildingClass", "buildingUse",
          "contractorName", "status", "valuation", "issueDate")


def record(number, *, jurisdiction="Redmond", description="NEW SFD W/ ATTACHED GARAGE",
           work_class="New - Single Family Dwelling", building_class="Residential", issued="11/9/2026"):
    return (jurisdiction, number, ADDRESS, work_class, building_class, description, "",
            "Permit Issued", "100000.00", issued)


def table(rows, paging=""):
    headers = ("Issue Date", "Jurisdiction", "Permit ID", "Permit Type", "Name",
               "MapTaxLot", "Situs Address", "Status")
    heading = "".join(f"<th>{header}</th>" for header in headers)
    return SimpleNamespace(
        url=RedmondCollector.source_url,
        content=(f'<table><tr>{heading}</tr>{rows}</table>'
                 f'<a href="{EXPORT}">Comma Delimited</a>{paging}').encode(),
    )


def row(number, jurisdiction="Redmond", kind="1 &amp; 2 Fam Dwelling (New Only)"):
    return (f"<tr><td>11-09-2026</td><td>{jurisdiction}</td><td>{number}</td>"
            f"<td>{kind}</td><td></td><td></td>"
            f"<td>{ADDRESS}</td><td>Permit Issued</td></tr>")


def export(*records):
    content = StringIO(newline="")
    writer = csv.writer(content)
    writer.writerow(FIELDS)
    writer.writerows(records)
    return SimpleNamespace(content=content.getvalue().encode())


class RedmondTests(unittest.TestCase):
    def test_reconciles_pages_and_rejects_county_or_accessory_work(self):
        collector = RedmondCollector()
        first = table(row(HOME) + row(COUNTY, "Deschutes County"), '<a href="?page=2">Last</a>')
        second = table(row(ADU) + row(DUPLEX))
        details = export(record(HOME), record(COUNTY, jurisdiction="Deschutes County"),
                         record(ADU, description="NEW SFD - ADU"), record(
                            DUPLEX, description="NEW DUPLEX, 2 ATTACHED UNITS",
                            work_class="New - Two Family Dwelling"))
        with patch.object(collector, "_get", side_effect=[first, second, details]):
            records, inspected = collector._evidence(object(), date(2026, 11, 6), date(2026, 11, 20))

        self.assertEqual(inspected, 4)
        result = {item.permit_number: classify_permit(item) for item in records}
        self.assertEqual(set(result), {HOME, DUPLEX})
        self.assertEqual(result[HOME].key, "OR|redmond|711-26-001774-dwl")
        self.assertEqual((result[HOME].classification, result[HOME].units), ("SINGLE_FAMILY", 1))
        self.assertEqual((result[DUPLEX].classification, result[DUPLEX].units), ("MULTIFAMILY", 2))
        self.assertEqual(result[DUPLEX].issued_date, "2026-11-09")

    def test_only_primary_city_commercial_structures_qualify(self):
        warehouse = "711-26-001001-STR"
        patio = "711-26-001002-STR"
        tenant_work = "711-26-001003-STR"
        sprinkler = "711-26-001001-FIRE"
        county = "247-26-001001-STR"
        inputs = [(warehouse, "Redmond", "22,000 SF warehouse and office building", "New - Commercial"),
                  (patio, "Redmond", "Freestanding patio cover for hotel dining", "New - Commercial"),
                  (tenant_work, "Redmond", "Existing hotel guest rooms", "Tenant Improvement - Commercial"),
                  (sprinkler, "Redmond", "Fire sprinklers for new warehouse", "New - Commercial"),
                  (county, "Deschutes County", "New office building", "New - Commercial")]
        body = table("".join(row(number, owner, "Structural") for number, owner, _, _ in inputs))
        details = export(*(record(number, jurisdiction=owner, description=description,
                                  work_class=work, building_class="Commercial")
                           for number, owner, description, work in inputs))
        collector = RedmondCollector()
        with patch.object(collector, "_get", side_effect=[body, details]):
            permits, inspected = collector._evidence(object(), date(2026, 11, 6), date(2026, 11, 20))
        self.assertEqual(inspected, len(inputs))
        permit, = permits
        self.assertEqual((permit.permit_number, classify_permit(permit).classification, permit.units),
                         (warehouse, "COMMERCIAL", None))

    def test_rejects_missing_malformed_or_disagreeing_in_scope_export(self):
        collector = RedmondCollector()
        for detail, diagnostic in (
            (export(), "identities disagree"),
            (export(record(HOME) + ("extra CSV value",)), "malformed"),
            (export(record(HOME, issued="11/10/2026")), "permit facts disagree"),
        ):
            with self.subTest(diagnostic=diagnostic):
                with patch.object(collector, "_get", side_effect=[table(row(HOME)), detail]):
                    with self.assertRaisesRegex(RuntimeError, diagnostic):
                        collector._evidence(object(), date(2026, 11, 6), date(2026, 11, 20))

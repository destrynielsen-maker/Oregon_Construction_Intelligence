from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
import csv
from html import unescape
import io
import json
import re

from oregon_permits.dashboard import write_public_data
from oregon_permits.models import Permit
from oregon_permits.scout_exports import STATE_CSV_FIELDS


STAMP = "2026-12-05T22:00:00+00:00"


class ScoutExportTests(TestCase):
    @staticmethod
    def permit(jurisdiction, number, issued_date="2026-11-03", **overrides):
        values = {
            "project_name": "New warehouse <phase A>",
            "issued_date": issued_date,
            "qualifies": True,
            "classification": "COMMERCIAL",
            "source_name": "Official permit record",
            "source_url": "https://example.test/public/permit",
            "first_seen_at": STAMP,
        }
        values.update(overrides)
        return Permit("OR", jurisdiction, number, **values)

    @staticmethod
    def read_csv(path):
        return list(csv.DictReader(io.StringIO(path.read_bytes().decode("utf-8"), newline="")))

    def test_statewide_csv_matches_dashboard_rows_and_dates(self):
        rows = [
            self.permit("Ontario", "653-26-000270-STR", owner="Owner of record", raw={"scope": ["new"], "amount": 0}),
            self.permit("Hillsboro", "west-01", issued_date="2026-11-19"),
            self.permit("Hermiston", "not-qualified", qualifies=False),
        ]
        with TemporaryDirectory() as temporary:
            target = Path(temporary)
            write_public_data(target, rows, [], STAMP)
            data = target / "data"
            state_json = json.loads((data / "permits.json").read_text(encoding="utf-8"))
            state_csv = self.read_csv(data / "permits.csv")

        self.assertEqual(state_json["generated_at"], STAMP)
        self.assertEqual(state_json["permits"], [row.to_dict() for row in rows[:2]])
        self.assertEqual(len(state_csv), len(state_json["permits"]))
        for record, line in zip(state_json["permits"], state_csv):
            self.assertEqual(tuple(line), STATE_CSV_FIELDS)
            self.assertEqual(Permit.from_dict(line).key, Permit.from_dict(record).key)
            self.assertEqual(line["issued_date"], record["issued_date"])
            self.assertEqual(line["classification"], record["classification"])
            self.assertEqual(line["source_url"], record["source_url"])
        self.assertEqual(state_json["permits"][0]["owner"], "Owner of record")
        self.assertEqual(state_json["permits"][0]["raw"], rows[0].raw)
        self.assertEqual(state_json["permits"][0]["first_seen_at"], STAMP)
        self.assertNotIn("owner", state_csv[0])
        self.assertNotIn("raw", state_csv[0])

    def test_eastern_issuer_csv_html_and_json_use_exact_public_subset(self):
        rows = [
            self.permit("Hermiston", "407-26-000290-STR", issued_date="2026-09-23"),
            self.permit("Malheur County", "541-26-000592-STR"),
            self.permit("Ontario", "653-26-000270-STR"),
            self.permit("La Grande", "489-26-001058-STR", issued_date="2026-11-12"),
            self.permit("Baker City", "124-26-000942-STR", issued_date="2026-11-18",
                        project_name="=example,\r\n & <phase B>", raw={"official_opened_date": "2026-10-18"}),
            self.permit("Ontario", "in-review", qualifies=False),
            self.permit("Portland", "west-01"),
            self.permit("Hermiston", "407-26-000609-STR", issued_date="2026-09-10"),
            self.permit("Pendleton", "673-26-000662-STR", issued_date="2026-11-09"),
            self.permit("Redmond", "711-26-001988-DWL", issued_date="2026-12-04"),
        ]
        targets = {
            "hermiston": [rows[0], rows[7]], "malheur-county": [rows[1]], "ontario": [rows[2]],
            "la-grande": [rows[3]], "baker-city": [rows[4]], "pendleton": [rows[8]], "redmond": [rows[9]],
        }
        with TemporaryDirectory() as temporary:
            public = Path(temporary)
            write_public_data(public, rows, [], STAMP)
            data = public / "data"
            index = (data / "scout-index.html").read_text(encoding="utf-8")
            self.assertIn('href="sources.json"', index)
            self.assertIn('href="permits.csv"', index)
            self.assertFalse((data / "scout-portland.json").exists())
            for slug, expected in targets.items():
                with self.subTest(issuer=slug):
                    stem = f"scout-{slug}"
                    csv_path = data / f"{stem}.csv"
                    csv_rows = self.read_csv(csv_path)
                    json_text = (data / f"{stem}.json").read_text(encoding="utf-8")
                    payload = json.loads(json_text)
                    for permit in expected:
                        self.assertTrue(any(f'"permit_number": "{permit.permit_number}"' in line
                                            for line in json_text.splitlines()))
                    html_text = (data / f"{stem}.csv.html").read_text(encoding="utf-8")
                    content = unescape(re.search(r"<pre>(.*?)</pre>", html_text, re.S)[1])
                    self.assertEqual(content.encode("utf-8"), csv_path.read_bytes())
                    self.assertNotIn("<phase", html_text)
                    self.assertEqual(payload["generated_at"], STAMP)
                    self.assertEqual(payload["issuer"], expected[0].jurisdiction)
                    self.assertEqual(
                        payload["permits"],
                        [dict(key=permit.key, **{k: v for k, v in permit.to_dict().items() if k != "raw"})
                         for permit in expected],
                    )
                    self.assertEqual([(r["key"], r["issued_date"]) for r in csv_rows],
                                     [(permit.key, permit.issued_date) for permit in expected])
                    for suffix in (".json", ".csv", ".csv.html"):
                        self.assertIn(f'href="{stem}{suffix}"', index)

            baker_line = self.read_csv(data / "scout-baker-city.csv")[0]
            self.assertEqual(baker_line["project_name"], "'=example,\r\n & <phase B>")

    def test_future_issuer_views_only_publish_when_data_appears_and_refresh_on_empty(self):
        with TemporaryDirectory() as temporary:
            public = Path(temporary)
            data = public / "data"
            write_public_data(public, [], [], STAMP)
            future = data / "scout-baker-city.json"
            self.assertFalse(future.exists())
            write_public_data(public, [self.permit("Baker City", "124-26-000942-STR")], [], STAMP)
            self.assertTrue(future.exists())
            write_public_data(public, [], [], STAMP)
            self.assertEqual(json.loads(future.read_text(encoding="utf-8"))["permits"], [])
            self.assertEqual(self.read_csv(data / "scout-baker-city.csv"), [])

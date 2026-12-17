import csv
import json
from pathlib import Path
import tempfile
import unittest

from oregon_permits.umatilla_planning import INTAKE, packet_hashes, reviewed_snapshot, write_planning


class UmatillaCityPlanningTests(unittest.TestCase):
    def test_separate_approval_and_docket_exclude_unrelated_september_entry(self):
        snapshot = reviewed_snapshot()
        rows = {row["case_id"]: row for row in snapshot["observations"]}
        self.assertEqual(set(rows), {"CU-2-26", "CU-3-26"})
        self.assertEqual(rows["CU-2-26"]["confirmed_action_date"], "2026-07-28")
        self.assertEqual(rows["CU-2-26"]["official_evidence_url"], "https://umatilla.civicweb.net/document/53689#page=4")
        self.assertEqual(rows["CU-2-26"]["official_confirmation_url"], "https://umatilla.civicweb.net/document/54002#page=4")
        self.assertIsNone(rows["CU-3-26"]["confirmed_action_date"])
        self.assertEqual(rows["CU-3-26"]["event_date"], "2026-11-24")
        self.assertEqual(snapshot["source_health"]["latest_official_record_date"], "2026-07-28")
        self.assertEqual(snapshot["source_health"]["latest_reviewed_meeting_date"], "2026-11-24")
        self.assertEqual(snapshot["reviewed_period"], {"start": "2026-07-28", "end": "2026-11-24"})
        self.assertIsNone(snapshot["next_edition"]["date"])
        self.assertEqual(len(packet_hashes(snapshot["observations"])), 4)

    def test_concept_plan_is_evidence_for_one_existing_planning_case(self):
        rows = {row["case_id"]: row for row in reviewed_snapshot()["observations"]}
        plan = rows["CU-2-26"]
        self.assertEqual(plan["key"], "OR:UMATILLA CITY:PLANNING:CU-2-26:2026-07-28:conditional_use_approved")
        self.assertEqual(plan["official_scope_url"], "https://umatilla.civicweb.net/document/53393#page=10")
        self.assertEqual(plan["official_plan_url"], "https://umatilla.civicweb.net/document/53393#page=26")
        self.assertEqual(plan["official_plan_sha256"], plan["official_scope_sha256"])
        self.assertIn("six townhomes in Building A", plan["summary"])
        self.assertIn("14 future townhomes across B (4), C (5) and D (5)", plan["summary"])
        self.assertIn("tax lot 2200", plan["summary"])
        self.assertIn("Columbia Boulevard", plan["site"])
        self.assertEqual(plan["parcel"], "5N2815AA, tax lot 2202")
        self.assertFalse({"units", "issue_date", "contractor"} & plan.keys())
        self.assertEqual(rows["CU-3-26"]["official_plan_url"], "")
        self.assertEqual(rows["CU-3-26"]["official_plan_sha256"], "")
        for field, invalid in (("official_plan_url", ""), ("official_plan_sha256", ""),
                               ("official_plan_url", "https://example.org/document/53393#page=26"),
                               ("official_plan_sha256", "0" * 64)):
            with self.subTest(field=field, invalid=invalid), self.assertRaises(ValueError):
                packet_hashes([{**plan, field: invalid}])

    def test_repeated_intake_preserves_identity_and_rejects_conflict(self):
        snapshot = reviewed_snapshot()
        raw = json.loads(INTAKE.read_text(encoding="utf-8"))
        raw["observations"] *= 2
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "intake.json"
            path.write_text(json.dumps(raw), encoding="utf-8")
            self.assertEqual(reviewed_snapshot(path), snapshot)
            raw["observations"][-1] = {**raw["observations"][-1], "summary": "Unverified outcome"}
            path.write_text(json.dumps(raw), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Conflicting Umatilla planning milestone"):
                reviewed_snapshot(path)

    def test_packet_links_fail_closed_and_match_json_csv_reader(self):
        snapshot = reviewed_snapshot()
        with tempfile.TemporaryDirectory() as folder:
            public_data = Path(folder)
            write_planning(public_data, snapshot)
            saved_json = json.loads((public_data / "umatilla-city-planning.json").read_text(encoding="utf-8"))
            self.assertEqual(saved_json, snapshot)
            with (public_data / "umatilla-city-planning.csv").open(encoding="utf-8", newline="") as stream:
                rows = list(csv.DictReader(stream))
            html = (public_data / "umatilla-city-planning.csv.html").read_text(encoding="utf-8")
            self.assertEqual(
                [{field: value or "" for field, value in row.items()} for row in snapshot["observations"]], rows
            )
            for row in rows:
                self.assertEqual(row["record_kind"], "planning")
                self.assertIn(row["official_evidence_url"], html)
            self.assertEqual(html.count(">Concept plan</a>"), 1)
            self.assertIn('href="https://umatilla.civicweb.net/document/53393#page=26"', html)
            mismatched = dict(rows[0], official_scope_sha256="0" * 64)
            with self.assertRaisesRegex(ValueError, "Conflicting official Umatilla packet hash"):
                packet_hashes([mismatched])

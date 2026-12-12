import csv
import json
from pathlib import Path
import tempfile
import unittest

from oregon_permits.la_grande_planning import INTAKE, reviewed_snapshot, write_planning


class LaGrandePlanningTests(unittest.TestCase):
    def test_signed_decision_and_docket_remain_separate(self):
        snapshot = reviewed_snapshot()
        self.assertEqual(snapshot["source_health"]["case_count"], 2)
        self.assertEqual(snapshot["source_health"]["observation_count"], 4)
        tiger = next(row for row in snapshot["observations"] if row["event_date"] == "2026-11-04")
        self.assertEqual(tiger["case_id"], "489-26-000069-PLNG")
        self.assertEqual(tiger["confirmed_action_date"], "2026-11-04")
        self.assertTrue(tiger["official_evidence_url"].endswith("#page=16"))
        docket = next(row for row in snapshot["observations"] if row["event_date"] == "2026-12-02")
        self.assertEqual(docket["case_id"], "02-SUB-25")
        self.assertIsNone(docket["confirmed_action_date"])
        self.assertEqual(docket["proposed_lots"], 13)

    def test_duplicate_review_replays_same_export_and_conflicts_fail(self):
        intake = json.loads(INTAKE.read_text(encoding="utf-8"))
        snapshot = reviewed_snapshot()
        intake["observations"] *= 2
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "planning.json"
            source.write_text(json.dumps(intake, ensure_ascii=False), encoding="utf-8")
            self.assertEqual(reviewed_snapshot(source), snapshot)
            intake["observations"].append({**intake["observations"][0], "proposed_lots": 70})
            source.write_text(json.dumps(intake, ensure_ascii=False), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Conflicting La Grande milestone"):
                reviewed_snapshot(source)

    def test_json_csv_and_reader_export_same_case_rows(self):
        snapshot = reviewed_snapshot()
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder)
            write_planning(data, snapshot)
            with (data / "la-grande-planning.csv").open(encoding="utf-8", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual([r["key"] for r in rows], [r["key"] for r in snapshot["observations"]])
            self.assertEqual(json.loads((data / "la-grande-planning.json").read_text(encoding="utf-8")), snapshot)
            reader = (data / "la-grande-planning.csv.html").read_text(encoding="utf-8")
            for row in rows:
                self.assertIn(row["official_evidence_url"], reader)
            self.assertTrue(all(row["record_kind"] == "planning" for row in rows))

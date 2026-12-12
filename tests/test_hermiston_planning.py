import csv
import json
from pathlib import Path
import tempfile
import unittest

from oregon_permits.hermiston_planning import INTAKE, reviewed_snapshot, write_planning


class HermistonPlanningTests(unittest.TestCase):
    def test_current_action_and_future_docket_use_distinct_dates(self):
        snapshot = reviewed_snapshot()
        self.assertEqual(snapshot["source_health"]["latest_official_record_date"], "2026-11-13")
        self.assertEqual(snapshot["source_health"]["latest_reviewed_meeting_date"], "2026-12-09")
        rows = snapshot["observations"]
        self.assertEqual([row["confirmed_action_date"] for row in rows], [None, "2026-11-13", "2026-11-12"])
        self.assertEqual(rows[0]["event_date"], snapshot["next_edition"]["date"])
        self.assertEqual({row["case_reference"] for row in rows}, {"4N2812BB TL 417,418,419,420,421,422,423"})
        self.assertEqual({row["case_reference_kind"] for row in rows}, {"assessor_map_and_tax_lots"})
        self.assertEqual({row["proposed_dwelling_units"] for row in rows}, {28})
        self.assertEqual(len({row["key"] for row in rows}), 3)
        self.assertEqual(len({row["case_key"] for row in rows}), 1)

    def test_repeat_and_conflict_handling(self):
        snapshot = reviewed_snapshot()
        raw = json.loads(INTAKE.read_text(encoding="utf-8"))
        duplicate = raw["observations"][0]
        raw["observations"].append({**duplicate, "tax_lots": list(reversed(duplicate["tax_lots"]))})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "intake.json"
            path.write_text(json.dumps(raw), encoding="utf-8")
            self.assertEqual(reviewed_snapshot(path), snapshot)
            raw["observations"][-1]["summary"] = "Unverified change"
            path.write_text(json.dumps(raw), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Conflicting Hermiston planning milestone"):
                reviewed_snapshot(path)

    def test_json_csv_and_reader_keep_exact_keys_dates_and_evidence(self):
        snapshot = reviewed_snapshot()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_planning(root, snapshot)
            with (root / "hermiston-planning.csv").open(encoding="utf-8", newline="") as stream:
                export = list(csv.DictReader(stream))
            reader = (root / "hermiston-planning.csv.html").read_text(encoding="utf-8")
            published = json.loads((root / "hermiston-planning.json").read_text(encoding="utf-8"))
            self.assertEqual(published, snapshot)
            self.assertEqual([row["key"] for row in export], [row["key"] for row in published["observations"]])
            self.assertEqual([row["confirmed_action_date"] for row in export], ["", "2026-11-13", "2026-11-12"])
            for row in export:
                self.assertEqual(row["record_kind"], "planning")
                self.assertIn(row["official_evidence_url"], reader)

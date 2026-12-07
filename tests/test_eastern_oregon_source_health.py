"""Verify an empty Oregon source window preserves previously accepted public evidence."""

from datetime import date, datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from xml.etree import ElementTree
import csv
import json
import shutil
import sys
import unittest

from oregon_permits import pipeline
from oregon_permits.collectors.base import CollectionResult
from oregon_permits.models import Permit
from oregon_permits.storage import load_permits


SOURCE = "https://aca-oregon.accela.com/oregon/Cap/CapHome.aspx?module=Building&TabName=Building"
BAKER = "Baker City"
CONTROL = "124-26-000942-STR"
ISSUED = "2026-11-18"
FIRST = datetime(2026, 12, 7, 0, 47, 32, tzinfo=timezone.utc)
SECOND = datetime(2026, 12, 7, 3, 0, 0, tzinfo=timezone.utc)


def _permit_fixture(number, issuer, date_string, basis="official"):
    return Permit(
        state="OR", jurisdiction=issuer, permit_number=number, issued_date=date_string,
        permit_type="Residential Structural", building_use="Single Family Dwelling",
        project_name="New detached single family dwelling", status="Permit Issued",
        source_name="Official permit fixture", source_url=SOURCE,
        raw={"work_proposed": "New", "type_of_use": "Single Family Dwelling",
             "report_kind": "residential", "source_building_family_authoritative": True,
             "source_issued_validated": True, "issued_date_basis": basis},
    )


class RetainedEasternSourceHealthTests(unittest.TestCase):
    def test_empty_success_shows_retained_official_range_separately(self):
        earlier = _permit_fixture("EARLIER", BAKER, "2026-11-03")
        latest = _permit_fixture("LATEST", BAKER, ISSUED)
        observed = _permit_fixture("OBSERVED", BAKER, "2026-12-05", "first_observed_issued")
        outside = _permit_fixture("OUTSIDE", "Ontario", "2026-12-06")
        result = CollectionResult(BAKER, [], SOURCE, "Verified query from Oct. 9 through Dec. 7.")
        saved = {p.key: p for p in (earlier, latest, observed, outside)}
        health = pipeline._success(result, 0, None, FIRST.isoformat(), date(2026, 12, 7), 30, saved)

        self.assertEqual(health["status"], "no_data")
        self.assertEqual(health["technical_status"], "ok")
        self.assertEqual((health["records_seen"], health["qualifying_records"]), (0, 0))
        self.assertIsNone(health["oldest_permit_date"])
        self.assertIsNone(health["newest_permit_date"])
        self.assertEqual(health["last_success_at"], FIRST.isoformat())
        self.assertTrue(health["cached_data_available"])
        self.assertEqual((health["cached_records"], health["cached_qualifying_records"]), (3, 3))
        self.assertEqual(health["cached_oldest_permit_date"], "2026-11-03")
        self.assertEqual(health["cached_newest_permit_date"], ISSUED)

    def test_no_retained_records_stays_empty(self):
        health = pipeline._success(CollectionResult(BAKER, [], SOURCE), 0, None,
                                   FIRST.isoformat(), date(2026, 12, 7), 30, {})
        self.assertEqual((health["technical_status"], health["status"]), ("ok", "no_data"))
        self.assertFalse(health["cached_data_available"])
        self.assertNotIn("cached_newest_permit_date", health)


def feed_items(folder):
    return {
        feed.name: [(item.findtext("guid"), item.findtext("pubDate"))
                    for item in ElementTree.parse(feed).findall("./channel/item")]
        for feed in folder.glob("*.xml")
    }


def hosted_replay():
    fixed_result = CollectionResult(BAKER, [], SOURCE, "No qualifying IDs in the bounded opening window.")
    collector = SimpleNamespace(name=BAKER, source_url=SOURCE, freshness_days=30, collect=lambda: fixed_result)
    public = Path("public")
    initial_public = json.loads((public / "data/permits.json").read_text(encoding="utf-8"))
    published_before = {
        (p["state"], p["jurisdiction"], p["permit_number"]): p["issued_date"]
        for p in initial_public["permits"]
    }
    assert published_before[("OR", BAKER, CONTROL)] == ISSUED

    with TemporaryDirectory() as temp:
        root = Path(temp)
        shutil.copytree("data", root / "data")
        shutil.copytree(public, root / "public")
        history = root / "data/permits.json"
        before = {key: p.issued_date for key, p in load_permits(history).items()}
        rss_before = feed_items(public / "feeds")
        assert len(rss_before) == 5
        with patch.object(pipeline, "COLLECTORS", [collector]), patch.object(pipeline, "datetime") as clock:
            clock.now.side_effect = (FIRST, SECOND)
            first = pipeline.run(root)["sources"][0]
            second = pipeline.run(root)["sources"][0]
        assert first["status"] == second["status"] == "no_data"
        assert first["last_success_at"] == FIRST.isoformat()
        assert second["last_attempt_at"] == second["last_success_at"] == SECOND.isoformat()
        assert second["records_seen"] == second["qualifying_records"] == 0
        assert second["newest_permit_date"] is None and second["cached_data_available"]
        assert second["cached_oldest_permit_date"] <= ISSUED == second["cached_newest_permit_date"]
        assert second["cached_qualifying_records"] >= 1
        after = {key: p.issued_date for key, p in load_permits(history).items()}
        assert after == before
        assert rss_before == feed_items(root / "public/feeds")

        data = root / "public/data"
        issued = json.loads((data / "permits.json").read_text(encoding="utf-8"))["permits"]
        with (data / "permits.csv").open(encoding="utf-8", newline="") as handle:
            csv_rows = list(csv.DictReader(handle))
        for entries in (issued, csv_rows):
            assert len(entries) == len(published_before)
            assert {(row["state"], row["jurisdiction"], row["permit_number"]): row["issued_date"]
                    for row in entries} == published_before
        scout = json.loads((data / "scout-baker-city.json").read_text(encoding="utf-8"))["permits"]
        assert any(p["permit_number"] == CONTROL and p["issued_date"] == ISSUED for p in scout)
        print(json.dumps({"source": second, "history": len(after), "public_count": len(issued),
                          "control": CONTROL, "control_date": ISSUED, "feeds_preserved": len(rss_before)}))


if __name__ == "__main__":
    if sys.argv[1:] == ["--hosted-replay"]:
        hosted_replay()
    else:
        unittest.main()

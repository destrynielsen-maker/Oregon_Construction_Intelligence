"""Validate the public Medford source and run publication checks in a temporary copy."""

from collections import Counter
import csv
from datetime import date, datetime, timezone
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from unittest.mock import patch
from xml.etree.ElementTree import parse

import requests

from oregon_permits import pipeline
from oregon_permits.collectors.medford import MedfordCollector
from oregon_permits.storage import load_permits


NOVEMBER = {
    "BRNW25-02980": 10, "BRNW26-02498": 16, "BRNW26-02592": 20, "BRNW26-02595": 12,
    "BRNW26-02623": 12, "BRNW26-02625": 20, "BRNW26-02787": 6, "BRNW26-02844": 5,
    "BRNW26-02912": 2, "BRNW26-02913": 2, "BRNW26-02914": 2, "BRNW26-03325": 4,
    "BRNW26-03421": 3, "BRNW26-03422": 3, "BRNW26-03555": 9, "BRNW26-03623": 17,
    "BRNW26-03765": 19,
}
DECEMBER = {
    "BRNW26-01934": 4, "BRNW26-01936": 4, "BRNW26-01937": 4, "BRNW26-02602": 1,
    "BRNW26-02956": 2, "BRNW26-03143": 7, "BRNW26-03246": 4, "BRNW26-03247": 4,
    "BRNW26-03352": 1, "BRNW26-03515": 7,
}
CONTROLS = {
    "BRNW26-02592": ("1607 RESA LN", "Single-family detached", 1),
    "BRNW26-01934": ("3634 LUCHU ST", "Townhouse", 1),
    "BRNW26-03143": ("1639 MEADOWS LN", "Duplex", 2),
}


def export_dates(rows):
    return {(row["jurisdiction"], row["permit_number"]): row["issued_date"] for row in rows}


def feeds(directory):
    return {
        path.name: {
            node.findtext("guid"): node.findtext("pubDate")
            for node in parse(path).findall("./channel/item")
        }
        for path in directory.glob("*.xml")
    }


def verify_collection(collector):
    accepted = {}
    for month, end, expected, counts in (
        (11, 30, NOVEMBER, {"Single-family detached": 12, "Townhouse": 5}),
        (12, 8, DECEMBER, {"Single-family detached": 5, "Townhouse": 3, "Duplex": 2}),
    ):
        start, through = date(2026, month, 1), date(2026, month, end)
        first = collector.collect(start=start, through=through)
        second = collector.collect(start=start, through=through)
        observed = {p.permit_number: p.issued_date for p in first.permits}
        assert first == second, "identical issuance windows differed on repeat"
        assert len(observed) == len(first.permits)
        assert observed == {number: date(2026, month, day).isoformat() for number, day in expected.items()}
        assert Counter(p.building_use for p in first.permits) == counts
        accepted.update((p.permit_number, p) for p in first.permits)
        print(first.note)

    for number, (address, kind, units) in CONTROLS.items():
        permit = accepted[number]
        assert permit.address.startswith(address)
        assert (permit.building_use, permit.units) == (kind, units)
        listing = requests.get(permit.source_url, timeout=30)
        listing.raise_for_status()
        assert number in listing.text and address in listing.text
        # ArcGIS's HTML directory renders date attributes as milliseconds.
        day_start = datetime.fromisoformat(permit.issued_date).replace(tzinfo=timezone.utc)
        stamp = int(day_start.timestamp()) * 1000 + 8 * 3_600_000
        assert f"<i>issued: </i> {stamp}" in listing.text
    rolling = collector.collect(through=date(2026, 12, 8))
    assert {p.permit_number for p in rolling.permits} == accepted.keys()
    return rolling


def verify_publication(collector, accepted):
    source = collector.name
    with TemporaryDirectory() as temp:
        sandbox = Path(temp)
        for directory in ("data", "public"):
            shutil.copytree(directory, sandbox / directory)
        history = sandbox / "data/permits.json"
        public = sandbox / "public/data"
        feed_dir = sandbox / "public/feeds"
        before = load_permits(history)
        previous_export = export_dates(json.loads((public / "permits.json").read_text())["permits"])
        previous_feeds = feeds(feed_dir)
        with patch.object(pipeline, "COLLECTORS", [collector]):
            with patch.object(collector, "collect", return_value=accepted):
                success = pipeline.run(sandbox)["sources"][0]
                second = pipeline.run(sandbox)["sources"][0]
            after = load_permits(history)
            accepted_keys = {permit.key for permit in accepted.permits}
            assert after.keys() == before.keys() | accepted_keys
            for key, permit in before.items():
                prior = permit.to_dict()
                current = after[key].to_dict()
                if key in accepted_keys:
                    assert current["last_seen_at"] >= prior["last_seen_at"], key
                    prior.pop("last_seen_at")
                    current.pop("last_seen_at")
                assert prior == current, key
            assert {"ok"} == {success["technical_status"], second["technical_status"]}
            assert success["qualifying_records"] == second["qualifying_records"] == len(accepted_keys)
            assert success["newest_permit_date"] == "2026-12-07"

            rows = json.loads((public / "permits.json").read_text())["permits"]
            exported = export_dates(rows)
            with (public / "permits.csv").open(newline="", encoding="utf-8") as stream:
                assert exported == export_dates(csv.DictReader(stream))
            expected = {(source, p.permit_number): p.issued_date for p in accepted.permits}
            assert exported == previous_export | expected

            current_feeds = feeds(feed_dir)
            assert current_feeds.keys() == previous_feeds.keys() and len(current_feeds) == 5
            for name, original in previous_feeds.items():
                updated = current_feeds[name]
                additions = updated.keys() - original.keys()
                assert additions <= accepted_keys
                assert len(original.keys() - updated.keys()) <= len(additions)
                assert all(original[guid] == updated[guid] for guid in original.keys() & updated.keys())
            ranked = sorted(rows, key=lambda row: (row["issued_date"], row["score"]), reverse=True)
            expected_feed = [
                f'{row["state"]}|{row["jurisdiction"].strip().lower()}|{row["permit_number"].strip().lower()}'
                for row in ranked[:250]
            ]
            assert list(current_feeds["new-construction.xml"]) == expected_feed
            assert current_feeds["commercial.xml"] == previous_feeds["commercial.xml"]

            response = requests.Response()
            response.status_code = 503
            response.url = collector.source_url
            with patch.object(requests.Session, "get", return_value=response):
                failed = pipeline.run(sandbox)["sources"][0]
            assert failed["technical_status"] == "error"
            retained_medford = [permit for permit in after.values() if permit.jurisdiction == source]
            assert failed["cached_records"] == len(retained_medford)
            assert failed["last_success_at"] == second["last_success_at"]
            assert failed["newest_permit_date"] == max(permit.issued_date for permit in retained_medford)
            assert load_permits(history) == after
            assert feeds(feed_dir) == current_feeds
            assert exported == export_dates(json.loads((public / "permits.json").read_text())["permits"])
            print(f"Preserved {len(before)} permit records and accepted {len(accepted_keys)} City of Medford keys")


if __name__ == "__main__":
    source = MedfordCollector()
    source.page_size = 7
    verify_publication(source, verify_collection(source))

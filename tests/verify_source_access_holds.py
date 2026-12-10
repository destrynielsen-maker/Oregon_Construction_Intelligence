"""Replay the current Oregon ledger without making requests to any agency."""

import csv
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from unittest.mock import patch
from xml.etree import ElementTree

from oregon_permits import pipeline
from oregon_permits.collectors.base import CollectionHold
from oregon_permits.storage import load_permits


EXPECTED = {"Gresham", "Ontario", "La Grande", "Baker City", "Pendleton"}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def issued(rows):
    result = {(row["jurisdiction"], row["permit_number"]): row["issued_date"] for row in rows}
    assert len(result) == len(rows)
    return result


def feed_dates(folder):
    return {
        path.name: {item.findtext("guid"): item.findtext("pubDate")
                    for item in ElementTree.parse(path).findall("./channel/item")}
        for path in folder.glob("*.xml")
    }


def verify():
    paused = [collector for collector in pipeline.COLLECTORS if isinstance(collector, CollectionHold)]
    assert {collector.name for collector in paused} == EXPECTED
    assert len(pipeline.COLLECTORS) == 16
    with TemporaryDirectory() as temporary:
        root = Path(temporary)
        for folder in ("data", "public"):
            shutil.copytree(folder, root / folder)
        history = root / "data/permits.json"
        published = root / "public/data"
        feeds = root / "public/feeds"
        original = {key: value.to_dict() for key, value in load_permits(history).items()}
        prior = issued(read_json(published / "permits.json")["permits"])
        previous_health = {row["source"]: row for row in read_json(published / "sources.json")["sources"]}
        previous_feeds = feed_dates(feeds)
        assert len(previous_feeds) == 5
        with patch.object(pipeline, "COLLECTORS", paused), patch("requests.Session.request") as network:
            report = pipeline.run(root)
        network.assert_not_called()
        assert report["total_collected_this_run"] == 0
        assert {key: value.to_dict() for key, value in load_permits(history).items()} == original
        assert issued(read_json(published / "permits.json")["permits"]) == prior
        with (published / "permits.csv").open(encoding="utf-8", newline="") as stream:
            assert issued(list(csv.DictReader(stream))) == prior
        assert feed_dates(feeds) == previous_feeds
        for source in report["sources"]:
            name = source["source"]
            before = previous_health[name]
            prior_count = sum(issuer == name for issuer, _id in prior)
            assert source["status"] == "degraded"
            assert source["cached_qualifying_records"] == prior_count > 0
            assert source["last_attempt_at"] == before["last_attempt_at"]
            assert source["last_success_at"] == before["last_success_at"]
            assert source["note"].startswith("Access hold. ")
            assert "Previously verified permits remain available." in source["note"]
            print(name, prior_count, source["newest_permit_date"], source["last_success_at"])
        print(f"Preserved {len(original)} ledger records, {len(prior)} public permits and five RSS feeds.")


if __name__ == "__main__":
    verify()

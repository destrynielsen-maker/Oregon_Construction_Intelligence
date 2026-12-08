from datetime import date, datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from requests import HTTPError

from oregon_permits import pipeline
from oregon_permits.classify import classify_permit
from oregon_permits.collectors.salem import SalemCollector
from oregon_permits.storage import load_permits


THROUGH = date(2026, 12, 7)


def row(object_id, number, use, description, *, revision="00"):
    return {
        "OBJECTID": object_id,
        "FOLDERRSN": 1000 + object_id,
        "FOLDERNUMBER": number,
        "PROPERTYADDRESS": "1 OAK AVE",
        "ISSUEDDATE": int(datetime(2026, 11, 19, 9, 37, tzinfo=timezone.utc).timestamp() * 1000),
        "SUBDESCRIPTION": use,
        "WORKDESCRIPTION": "New",
        "STATUS": "Issued",
        "FOLDERDESCRIPTION": description,
        "FOLDERREVISION": revision,
    }


def id_response(*object_ids):
    return Mock(json=Mock(return_value={"objectIdFieldName": "OBJECTID", "objectIds": list(object_ids)}))


def page_response(*rows):
    return Mock(json=Mock(return_value={"features": [{"attributes": value} for value in rows]}))


class SalemCollectorTests(TestCase):
    def setUp(self):
        self.collector = SalemCollector()
        self.collector.page_size = 2
        self.session = Mock()
        self.duplex = row(1, "26-000001-DW", "Duplex", "New duplex")

    def test_reconciles_batches_and_excludes_accessory_civil_and_revision_rows(self):
        repeated = {**self.duplex, "OBJECTID": 2}
        commercial = row(3, "26-000003-BP", "Commercial", "Construction of a new multi-tenant commercial pad building")
        accessory = row(4, "26-000004-BP", "Commercial", "New covered trash enclosure")
        civil = row(5, "26-000005-BP", "Commercial-Civil site work only", "Civil work for a new warehouse")
        revision = row(6, "26-000006-BP", "Commercial", "New commercial building", revision="01")
        self.session.get.side_effect = [
            id_response(6, 4, 2, 1, 3, 5), page_response(self.duplex, repeated),
            page_response(commercial, accessory), page_response(civil, revision),
        ]

        result = self.collector.collect(self.session, through=THROUGH)

        self.assertEqual(["26-000001-DW", "26-000003-BP"], [permit.permit_number for permit in result.permits])
        self.assertEqual(["MULTIFAMILY", "COMMERCIAL"], [classify_permit(permit).classification for permit in result.permits])
        self.assertEqual(result.permits[0].issued_date, "2026-11-19")
        self.assertIn("FOLDERRSN+%3D+1001", result.permits[0].source_url)
        self.assertIn("Reconciled 6", result.note)
        first_query = self.session.get.call_args_list[0].kwargs["params"]
        self.assertIn("ISSUEDDATE >= TIMESTAMP '2026-10-24", first_query["where"])
        self.assertNotIn("CREATEDDATE", first_query["where"])
        self.assertEqual(["1,2", "3,4", "5,6"], [
            call.kwargs["params"]["objectIds"] for call in self.session.get.call_args_list[1:]
        ])

    def test_missing_page_ids_and_conflicting_permit_fail_collection(self):
        self.session.get.side_effect = [id_response(1, 2), page_response(self.duplex)]
        with self.assertRaisesRegex(RuntimeError, "did not match"):
            self.collector.collect(self.session, through=THROUGH)

        conflict = {**self.duplex, "OBJECTID": 2, "PROPERTYADDRESS": "2 OAK AVE"}
        self.session.get.side_effect = [id_response(1, 2), page_response(self.duplex, conflict)]
        with self.assertRaisesRegex(RuntimeError, "conflicting"):
            self.collector.collect(self.session, through=THROUGH)

    def test_successful_empty_issue_window_reports_search_scope(self):
        self.session.get.return_value = id_response()
        result = self.collector.collect(self.session, through=THROUGH)
        self.assertEqual(result.permits, [])
        self.assertIn("issued 2026-10-24 through 2026-12-07", result.note)
        self.assertIn("Reconciled 0", result.note)

    def test_later_page_failure_preserves_last_success_and_saved_record(self):
        collect = self.collector.collect
        failure = Mock()
        failure.raise_for_status.side_effect = HTTPError("503 from official ArcGIS service")
        new_building = row(2, "26-000002-DW", "Single Family", "New single-family house")
        self.collector.page_size = 1
        self.session.get.side_effect = [
            id_response(1), page_response(self.duplex), id_response(2, 3), page_response(new_building), failure,
        ]
        with TemporaryDirectory() as temp, patch.object(pipeline, "COLLECTORS", [self.collector]), patch.object(
            self.collector, "collect", side_effect=lambda: collect(self.session, through=THROUGH)
        ):
            root = Path(temp)
            first = pipeline.run(root)["sources"][0]
            saved_before = load_permits(root / "data" / "permits.json")
            second = pipeline.run(root)["sources"][0]
            saved_after = load_permits(root / "data" / "permits.json")

        self.assertEqual(saved_before, saved_after)
        self.assertEqual(len(saved_after), 1)
        self.assertEqual(second["technical_status"], "error")
        self.assertEqual(second["last_success_at"], first["last_success_at"])
        self.assertEqual(second["cached_records"], 1)

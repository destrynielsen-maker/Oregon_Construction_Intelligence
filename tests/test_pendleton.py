from datetime import date
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from bs4 import BeautifulSoup
from requests.exceptions import HTTPError

from oregon_permits.classify import classify_permit
from oregon_permits.collectors.pendleton import PendletonCollector
import test_ontario


class PendletonTests(unittest.TestCase):
    def test_city_agency_and_issued_lifecycle_are_all_required(self):
        scoped = test_ontario.OntarioTests.row("673-26-000712-DWL", "PENDLETON").replace(
            "agencyCode=ONTARIO", "agencyCode=PENDLETON").replace(
            "1701 SKOOKUM DR, ONTARIO OR 97914", "1817 SE LADOW AVE, PENDLETON OR 97801")
        county = scoped.replace("673-26-000712-DWL", "879-26-001744-STR").replace(
            "PENDLETON</td>", "UMATILLA_CO</td>").replace(
            "agencyCode=PENDLETON", "agencyCode=UMATILLA_CO")
        outside = scoped.replace("673-26-000712-DWL", "673-26-001021-DWL").replace(
            "PENDLETON OR 97801", "HELIX OR 97835")
        pending = scoped.replace("673-26-000712-DWL", "673-26-000749-STR").replace(
            "Permit Issued", "Ready to Issue")
        page = test_ontario.OntarioTests.page(scoped + county + outside + pending, 1, 4, 4)
        collector = PendletonCollector()
        rows = collector._search_rows(
            BeautifulSoup(page.text, "html.parser"), page.url, date(2026, 10, 1), date(2026, 10, 15))
        self.assertEqual([r.number for r in rows if r.selected], ["673-26-000712-DWL"])

    def test_verified_workflow_gives_official_date_and_stable_city_identity(self):
        collector = PendletonCollector()
        number = "673-26-000662-STR"
        url = test_ontario.DETAIL.replace("agencyCode=ONTARIO", "agencyCode=PENDLETON")
        row = SimpleNamespace(number=number, opened=date(2026, 10, 8), url=url,
                              status="Permit Issued", permit_type="Commercial Structural",
                              address="4300 SW HOUTAMA RD, PENDLETON OR 97801")
        detail = SimpleNamespace(url=url, text=f"""<h1>Record {number}</h1>
            <div><span>Type of Work:</span> New</div>
            <div><span>Category of Construction:</span> Commercial</div>
            <h1>Project Description:</h1><span>Build a new commercial building.</span>""")
        workflow = SimpleNamespace(json=lambda: {"d": test_ontario.ISSUED_TASK.replace("11/03/2026", "11/09/2026")})
        with patch.object(collector, "_request", side_effect=[detail, workflow]) as request:
            permit = classify_permit(collector._permit(object(), row, date(2026, 12, 5)))
        self.assertEqual((permit.key, permit.issued_date, permit.classification),
                         ("OR|pendleton|673-26-000662-str", "2026-11-09", "COMMERCIAL"))
        self.assertEqual(permit.raw["issuing_agency_code"], "673")
        self.assertEqual(request.call_args_list[1].kwargs["json"]["agencyCode"], "PENDLETON")

    def test_rate_limit_stops_collection_on_the_first_response(self):
        collector = PendletonCollector()
        session = Mock()
        session.request.return_value.raise_for_status.side_effect = HTTPError("429 Too Many Requests")
        with patch("oregon_permits.collectors.pendleton.sleep") as delay:
            with self.assertRaisesRegex(HTTPError, "429"):
                collector.collect(session, date(2026, 12, 5))
        session.request.assert_called_once()
        delay.assert_not_called()

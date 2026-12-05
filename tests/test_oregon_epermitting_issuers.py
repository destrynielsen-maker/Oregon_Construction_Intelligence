from datetime import date
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from bs4 import BeautifulSoup

from oregon_permits.classify import classify_permit
from oregon_permits.collectors.ontario import BakerCityCollector, LaGrandeCollector, OntarioCollector
import test_ontario


class LaGrandeTests(unittest.TestCase):
    def test_exact_la_grande_authority_and_opened_search_scope(self):
        la_grande = test_ontario.OntarioTests.row("489-26-001058-STR", "LAGRANDE").replace(
            "agencyCode=ONTARIO", "agencyCode=LAGRANDE")
        mixed = test_ontario.OntarioTests.page(la_grande + test_ontario.OntarioTests.row(), 1, 2, 2)
        document = BeautifulSoup(mixed.text, "html.parser")
        start, end = date(2026, 10, 1), date(2026, 10, 15)
        la_grande_rows = LaGrandeCollector()._search_rows(document, mixed.url, start, end)
        ontario_rows = OntarioCollector()._search_rows(document, mixed.url, start, end)
        self.assertEqual([r.number for r in la_grande_rows if r.selected], ["489-26-001058-STR"])
        self.assertEqual([r.number for r in ontario_rows if r.selected], ["653-26-000270-STR"])
        self.assertIn("Other Union County places require separate checks", LaGrandeCollector.geographic_coverage)
        self.assertEqual(OntarioCollector.geographic_coverage, "")


class BakerCityTests(unittest.TestCase):
    def test_industrial_shell_uses_exact_public_id_and_department_specific_scope(self):
        collector = BakerCityCollector()
        known = "124-26-000942-STR"
        detail_url = test_ontario.DETAIL.replace("agencyCode=ONTARIO", "agencyCode=BAKER_CITY")
        boilerplate = """<div><span>Type of Work:</span> New</div>
            <div><span>Category of Construction:</span> Industrial</div>
            <div><h1><span>Project Description:</span></h1>
            <span>Foundation and Shell only for 12000 sft processing, warehousing and distribution facility</span></div>"""
        detail = SimpleNamespace(url=detail_url, text=f"""
            <span id="ctl00_PlaceHolderMain_lblPermitNumber">{known}</span>{boilerplate}""")
        workflow = SimpleNamespace(json=lambda: {"d": test_ontario.ISSUED_TASK.replace("11/03/2026", "11/18/2026")})
        row = SimpleNamespace(number=known, opened=date(2026, 10, 15), status="Permit Issued",
                              permit_type="Commercial Structural", address="225 SETTLERS LP RD", url=detail_url)
        with patch.object(collector, "_request", side_effect=[detail, workflow]) as request:
            permit = classify_permit(collector._permit(object(), row, date(2026, 12, 5)))
        self.assertTrue(permit.qualifies)
        self.assertEqual((permit.key, permit.issued_date, permit.classification),
                         ("OR|baker city|124-26-000942-str", "2026-11-18", "COMMERCIAL"))
        self.assertEqual(request.call_args_list[1].kwargs["json"]["agencyCode"], "BAKER_CITY")
        self.assertNotIn("industrial", OntarioCollector.building_uses)
        self.assertNotIn("industrial", LaGrandeCollector.building_uses)
        equipment = SimpleNamespace(url=detail_url, text=detail.text.replace(
            "Foundation and Shell only for 12000 sft processing, warehousing and distribution facility",
            "Install process equipment on an industrial work pad"))
        with patch.object(collector, "_request", return_value=equipment) as fetch:
            self.assertIsNone(collector._permit(object(), row, date(2026, 12, 5)))
        fetch.assert_called_once()
        unrelated = BeautifulSoup(detail.text.replace(known, "124-26-001019-STR"), "html.parser")
        self.assertFalse(collector._record_matches(unrelated, known))

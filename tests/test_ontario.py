from datetime import date
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from bs4 import BeautifulSoup

from oregon_permits.classify import classify_permit
from oregon_permits.collectors.ontario import OntarioCollector


DETAIL = "https://aca-oregon.accela.com/oregon/Cap/CapDetail.aspx?Module=Building&agencyCode=ONTARIO"
NEW_HOME = "653-26-000270-STR"
ISSUED_TASK = """<table>
<tr><td>Permit Issuance</td></tr>
<tr><td>Due on 10/16/2026. Marked as Permit Issued on 11/03/2026</td></tr>
<tr><td>Other task</td></tr>
<tr><td>Marked as Permit Issued on 12/05/2026</td></tr>
</table>"""


class OntarioTests(unittest.TestCase):
    def setUp(self):
        self.c = OntarioCollector()

    @staticmethod
    def row(number=NEW_HOME, agency="ONTARIO", status="Permit Issued"):
        return (
            "<tr><td></td><td></td>"
            f'<td><a href="{DETAIL}">{number}</a></td>'
            f"<td>{status}</td><td>Residential Structural</td><td>{agency}</td>"
            "<td></td><td>10/15/2026</td><td></td><td>1701 SKOOKUM DR, ONTARIO OR 97914</td></tr>"
        )

    @staticmethod
    def page(rows, low=1, high=1, total=1, paging=""):
        return SimpleNamespace(
            url=OntarioCollector.source_url,
            text=f"""<span>Showing {low}-{high} of {total}</span>
            <table id="ctl00_PlaceHolderMain_dgvPermitList_gdvPermitList">
            <tr><th>Permit/Application Number</th><th>Status</th><th>Agency</th><th>Opened</th></tr>
            {rows}</table>{paging}""",
        )

    def test_public_result_paging_preserves_issuer_separation_and_opened_date(self):
        other = self.row("541-26-000269-STR", "MALHEUR")
        later = self.page(other, 2, 2, 2)
        first = self.page(self.row(), 1, 1, 2,
                          "<a href=\"javascript:__doPostBack('public-next','')\">Next &gt;</a>")
        with patch.object(self.c, "_request", return_value=object()), \
             patch.object(self.c, "_post_form", side_effect=[first, later]) as post:
            rows = self.c._window(object(), date(2026, 10, 1), date(2026, 10, 15))
        self.assertEqual([(r.number, r.selected) for r in rows], [(NEW_HOME, True), ("541-26-000269-STR", False)])
        self.assertEqual(rows[0].opened, date(2026, 10, 15))
        self.assertEqual(post.call_args_list[1].args[2], "public-next")

    def test_unreconciled_page_or_state_is_rejected(self):
        page = self.page(self.row(), 1, 2, 2)
        with patch.object(self.c, "_request", return_value=object()), \
             patch.object(self.c, "_post_form", return_value=page):
            with self.assertRaisesRegex(RuntimeError, "do not reconcile"):
                self.c._window(object(), date(2026, 10, 1), date(2026, 10, 15))
        forged = BeautifulSoup(self.page(self.row(agency="ONTARIO").replace(
            "agencyCode=ONTARIO", "agencyCode=MALHEUR")).text, "html.parser")
        with self.assertRaisesRegex(RuntimeError, "issuing authority"):
            self.c._search_rows(forged, self.c.source_url, date(2026, 10, 1), date(2026, 10, 15))

    def test_issue_date_uses_only_matching_result_within_the_issuance_task(self):
        self.assertEqual(self.c._issue_date(ISSUED_TASK), date(2026, 11, 3))
        self.assertIsNone(self.c._issue_date(ISSUED_TASK.replace("Permit Issued on 11/03/2026", "Ready to Issue on 11/03/2026")))
        conflict = ISSUED_TASK.replace("on 11/03/2026", "on 11/03/2026. Marked as Permit Issued on 11/04/2026")
        with self.assertRaisesRegex(RuntimeError, "conflicting official"):
            self.c._issue_date(conflict)

    def test_qualifying_new_home_requires_work_scope_and_verified_issue_event(self):
        detail = SimpleNamespace(url=DETAIL, text=f"""<h1>Record {NEW_HOME}</h1>
            <div><span>Type of Work:</span> New</div>
            <div><span>Category of Construction:</span> Single Family Dwelling</div>
            <div><h1><span>Project Description:</span></h1><span>New single family home and attached garage</span></div>""")
        workflow = SimpleNamespace(json=lambda: {"d": ISSUED_TASK})
        row = SimpleNamespace(number=NEW_HOME, opened=date(2026, 10, 15), status="Permit Issued",
                              permit_type="Residential Structural", address="1701 SKOOKUM DR", url=DETAIL)
        with patch.object(self.c, "_request", side_effect=[detail, workflow]):
            permit = classify_permit(self.c._permit(object(), row, date(2026, 12, 5)))
        self.assertEqual((permit.key, permit.issued_date, permit.units), ("OR|ontario|653-26-000270-str", "2026-11-03", 1))
        self.assertTrue(permit.qualifies)
        self.assertEqual(permit.raw["official_opened_date"], "2026-10-15")
        self.assertIsNone(permit.contractor)
        alteration = SimpleNamespace(url=DETAIL, text=detail.text.replace("Work:</span> New", "Work:</span> Alteration"))
        with patch.object(self.c, "_request", return_value=alteration) as fetch:
            self.assertIsNone(self.c._permit(object(), row, date(2026, 12, 5)))
        fetch.assert_called_once()

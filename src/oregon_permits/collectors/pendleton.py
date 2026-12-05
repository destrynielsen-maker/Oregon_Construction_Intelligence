"""New primary issued permits in the Pendleton agency of Oregon ePermitting."""
import re
from time import sleep

from requests import Session

from .ontario import _PublicEPermittingCollector


_PENDLETON_CITY = re.compile(r",\s*Pendleton,?\s+OR\s+\d{5}(?:-\d{4})?$", re.I)
_LIFECYCLE = {
    "Permit Issued", "Under Insp/Revisions Rcvd", "Finaled", "Final Inspection Complete",
    "CO Issued", "TCO Issued", "Expired",
}


class PendletonCollector(_PublicEPermittingCollector):
    name = "Pendleton"
    search_city = "Pendleton"
    agency_code = "PENDLETON"
    issuer_code = "673"
    authority_name = "Oregon Building Codes Division for the City of Pendleton"
    source_name = "Oregon Building Codes Division, Pendleton ePermitting"
    geographic_coverage = (
        " Coverage requires a Pendleton jobsite address and the PENDLETON permit agency. "
        "Umatilla County permits that share the postal city are outside this scope."
    )

    def collect(self, session=None, today=None):
        if session is not None:
            return super().collect(session, today)
        with Session() as public_session:
            public_session.headers["User-Agent"] = (
                "OregonConstructionIntelligence/0.1 (+public-permit-research; respectful polling)"
            )
            return super().collect(public_session, today)

    def _request(self, session, method, url, path, **kwargs):
        response = super()._request(session, method, url, path, **kwargs)
        # Pace public requests and stop the run if the portal returns HTTP 429.
        sleep(2)
        return response

    def _search_rows(self, document, result_url, start, end):
        rows = super()._search_rows(document, result_url, start, end)
        for row in rows:
            if row.selected:
                row.selected = row.status in _LIFECYCLE and bool(_PENDLETON_CITY.search(row.address))
        return rows

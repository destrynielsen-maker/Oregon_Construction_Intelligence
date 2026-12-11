"""Primary new buildings from the Deschutes County public issue-date reports."""
import csv
from datetime import date, datetime, timedelta
from io import StringIO
import re
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

from bs4 import BeautifulSoup

from .base import CollectionResult, new_session
from ..models import Permit


_HOST = "webapps.deschutes.org"
_PATH = "/CDDPermits/"
_EXPORT = "/CDDPermits/Building/Export"
_TABLE_HEADER = ("Issue Date", "Jurisdiction", "Permit ID", "Permit Type", "Name",
                 "MapTaxLot", "Situs Address", "Status")
_EXPORT_FIELDS = {
    "jurisdiction", "permitID", "situs", "workClass", "buildingClass", "buildingUse",
    "contractorName", "status", "valuation", "issueDate",
}
_HOMES = {
    "New - Single Family Dwelling": ("Single Family Dwelling", 1),
    "New - Two Family Dwelling": ("Two Family Dwelling", 2),
}
_ISSUED = {"Permit Issued", "Permit Issued/Under Insp", "Finaled"}
_NEW_DWELLING = re.compile(
    r"\b(?:new\s+(?:(?:attached|detached)\s+)?(?:sfd|single[- ]family|two[- ]family|"
    r"dwelling|house|home|duplex|townhome|townhouse)|nsfd)\b", re.I)
_TOWNHOUSE = re.compile(r"\b(?:townhouse|townhome)\b", re.I)
_NON_PRIMARY = re.compile(
    r"\b(?:adu|accessory dwelling|manufactured home|mobile home|temporary structure|"
    r"(?:garage|shop|shed|foundation) only|tenant improvement|interior remodel)\b", re.I)
_NEW_COMMERCIAL = re.compile(
    r"\b(?:warehouse|office building|hotel|motel|new\s+(?:commercial|retail|industrial)\s+building)\b", re.I)
_COMMERCIAL_COMPONENT = re.compile(
    r"\b(?:patio cover|canopy|accessory structure|standalone sign|fire alarm|fire sprinkler|"
    r"addition|alteration|remodel|replacement|(?:foundation|footings?)\s+only)\b", re.I)


def _clean(value):
    return " ".join((value or "").split())


def _text(element):
    return _clean(element.get_text(" ", strip=True))


class DeschutesCddBuildingCollector:
    name: str
    issuing_agency_code: str
    source_name: str
    issuer_scope: str
    exclusions: str
    source_url = f"https://{_HOST}{_PATH}"
    include_commercial = False
    include_townhouses = False
    freshness_days = 14
    lookback_days = 30
    search_window_days = 15
    max_pages = 40

    @staticmethod
    def _official(url, path):
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.netloc != _HOST or parts.path.casefold() != path.casefold():
            raise RuntimeError("Deschutes CDD report points outside the official county route")
        return url

    def _get(self, session, url, path):
        self._official(url, path)
        response = session.get(url, timeout=(8, 22), allow_redirects=False)
        response.raise_for_status()
        self._official(response.url, path)
        if response.status_code != 200 or len(response.content) > 3_000_000:
            raise RuntimeError("Unexpected Deschutes CDD report response")
        return response

    @staticmethod
    def _table(page):
        table = page.find("table")
        if not table or tuple(_text(cell) for cell in table.find_all("th")) != _TABLE_HEADER:
            raise RuntimeError("Deschutes CDD county permit table headers changed")
        records = []
        for row in table.find_all("tr"):
            cells = [_text(cell) for cell in row.find_all("td", recursive=False)]
            if not cells or (len(cells) == 1 and re.match(r"no (permits|records|results)\b", cells[0], re.I)):
                continue
            if len(cells) != len(_TABLE_HEADER):
                raise RuntimeError("Unexpected Deschutes CDD county permit table row")
            records.append(cells)
        return records

    def _evidence(self, session, start, end):
        params = {"StartDate": start.isoformat(), "EndDate": end.isoformat(),
                  "sort": "permitID", "sortdir": "ASC"}
        record_types = r"(?:DWL|STR)" if self.include_commercial else "DWL"
        permit_number = re.compile(rf"{self.issuing_agency_code}-\d{{2}}-\d{{6}}-{record_types}")
        first = self._get(session, f"{self.source_url}?{urlencode(params)}", _PATH)
        document = BeautifulSoup(first.content, "html.parser")
        anchors = document.find_all("a", href=True)
        export_links = {a["href"] for a in anchors if _text(a) == "Comma Delimited"}
        if len(export_links) != 1:
            raise RuntimeError("Deschutes CDD county table has no unique native CSV download")
        export_url = self._official(urljoin(first.url, export_links.pop()), _EXPORT)
        query = parse_qs(urlsplit(export_url).query)
        if query.get("startDate") != [start.isoformat()] or query.get("endDate") != [end.isoformat()]:
            raise RuntimeError("Deschutes CDD county CSV date window disagrees with the table")
        last_links = {a["href"] for a in anchors if _text(a) == "Last"}
        if len(last_links) > 1:
            raise RuntimeError("Deschutes CDD county table has ambiguous last page")
        pages = 1
        if last_links:
            parsed = parse_qs(urlsplit(last_links.pop()).query)
            pages = int(parsed["page"][0])
        if not 1 <= pages <= self.max_pages:
            raise RuntimeError("Deschutes CDD county table page count exceeds the bounded search")

        first_rows = self._table(document)
        seen = set()
        selected = {}
        for page_number in range(1, pages + 1):
            page_url = f"{self.source_url}?{urlencode({**params, 'page': page_number})}"
            if page_number == 1:
                rows = first_rows
            else:
                response = self._get(session, page_url, _PATH)
                rows = self._table(BeautifulSoup(response.content, "html.parser"))
            if (page_number < pages and len(rows) != len(first_rows)) or (
                page_number != 1 and not 0 < len(rows) <= len(first_rows)
            ):
                raise RuntimeError("Deschutes CDD county permit page did not reconcile")
            for printed, jurisdiction, number, kind, _, _, address, status in rows:
                key = (jurisdiction, number)
                if not number or key in seen:
                    raise RuntimeError("Deschutes CDD county table repeated or omitted a permit ID")
                seen.add(key)
                issued = datetime.strptime(printed, "%m-%d-%Y").date()
                if not start <= issued <= end:
                    raise RuntimeError("Deschutes CDD county table returned an issue date outside the search")
                if jurisdiction == self.name and permit_number.fullmatch(number):
                    selected[number] = (issued, kind, status, address, page_url)

        export = self._get(session, export_url, _EXPORT)
        reader = csv.DictReader(StringIO(export.content.decode("utf-8-sig"), newline=""))
        if not _EXPORT_FIELDS <= set(reader.fieldnames or ()) or len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise RuntimeError("Deschutes CDD county CSV headers changed")
        details = {}
        for row in reader:
            number = row["permitID"] or ""
            if row["jurisdiction"] != self.name or not permit_number.fullmatch(number):
                continue
            if None in row or any(value is None for value in row.values()) or number in details:
                raise RuntimeError("Deschutes CDD selected building CSV row is malformed or repeated")
            details[number] = row
        if details.keys() != selected.keys():
            raise RuntimeError("Deschutes CDD county table and CSV building identities disagree")
        permits = []
        for number, (issued, kind, status, address, page_url) in selected.items():
            row = details[number]
            if (datetime.strptime(row["issueDate"], "%m/%d/%Y").date() != issued
                    or _clean(row["status"]) != status or _clean(row["situs"]) != address):
                raise RuntimeError("Deschutes CDD county table and CSV permit facts disagree")
            description = _clean(row["buildingUse"])
            if status not in _ISSUED or not address or _NON_PRIMARY.search(description):
                continue
            if number.endswith("-DWL"):
                scope = _HOMES.get(row["workClass"])
                description_type = _NEW_DWELLING
                if self.include_townhouses and row["workClass"] == "New - Townhouse":
                    scope = ("Townhouse", None)
                    description_type = _TOWNHOUSE
                if (kind != "1 & 2 Fam Dwelling (New Only)" or row["buildingClass"] != "Residential"
                        or not scope or not description_type.search(description)):
                    continue
                building_use, units = scope
                family = "residential"
            else:
                if (kind != "Structural" or row["buildingClass"] != "Commercial"
                        or row["workClass"] != "New - Commercial" or not _NEW_COMMERCIAL.search(description)
                        or _COMMERCIAL_COMPONENT.search(description)):
                    continue
                building_use, units = "Commercial", None
                family = "commercial"
            valuation = _clean(row["valuation"]).replace(",", "").removeprefix("$")
            permits.append(Permit(
                state="OR", jurisdiction=self.name, permit_number=number, issued_date=issued.isoformat(),
                permit_type=row["workClass"], building_use=building_use, units=units,
                project_name=description, address=address, status=status,
                valuation=float(valuation) if valuation else None,
                contractor=_clean(row["contractorName"]) or None,
                source_name=self.source_name,
                source_url=page_url,
                raw={"work_proposed": "New", "type_of_use": building_use, "report_kind": family,
                     "source_building_family_authoritative": True, "source_new_construction_subtype": True,
                     "source_issued_validated": True, "issuing_agency_code": self.issuing_agency_code,
                     "county_export_url": export_url},
            ))
        return permits, len(seen)

    def collect(self, session=None, today=None):
        if session is None:
            with new_session() as public_session:
                return self.collect(public_session, today)
        today = today or date.today()
        start = today - timedelta(days=self.lookback_days - 1)
        cursor = start
        permits = {}
        inspected = 0
        while cursor <= today:
            stop = min(cursor + timedelta(days=self.search_window_days - 1), today)
            rows, count = self._evidence(session, cursor, stop)
            inspected += count
            for permit in rows:
                if permit.key in permits:
                    raise RuntimeError("Deschutes CDD permit identity repeated across date windows")
                permits[permit.key] = permit
            cursor = stop + timedelta(days=1)
        scope = "new one- and two-family dwellings"
        if self.include_townhouses:
            scope += " and explicitly described new townhouses"
        if self.include_commercial:
            scope += " and explicitly described primary commercial buildings"
        return CollectionResult(
            self.name,
            sorted(permits.values(), key=lambda p: (p.issued_date, p.permit_number), reverse=True),
            self.source_url,
            f"{self.issuer_scope} {inspected} county table rows inspected from {start} through {today}. "
            f"Issued and finaled {scope}, with identity, issue date, status and site matched between the "
            f"county table and export. {self.exclusions}",
        )

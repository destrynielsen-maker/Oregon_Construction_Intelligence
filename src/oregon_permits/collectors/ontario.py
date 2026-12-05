"""Issued primary building permits from Oregon's public ePermitting workflow."""
from datetime import date, datetime, timedelta
import re
from types import SimpleNamespace
from urllib.parse import parse_qs, urljoin, urlsplit

from bs4 import BeautifulSoup

from .base import CollectionResult, new_session
from ..models import Permit


_HOST = "aca-oregon.accela.com"
_CAP_HOME = "/oregon/Cap/CapHome.aspx"
_CAP_DETAIL = "/oregon/Cap/CapDetail.aspx"
_SEARCH = "ctl00$PlaceHolderMain$btnNewSearch"
_GRID = "ctl00_PlaceHolderMain_dgvPermitList_gdvPermitList"
_NUMBER = re.compile(r"(\d{3})-\d{2}-\d{6}-(?:STR|DWL)")
_COUNT = re.compile(r"Showing\s+(\d+)-(\d+)\s+of\s+(\d+)")
_PAGING = re.compile(r"javascript:__doPostBack\('([^']+)',''\)")
_ISSUED = re.compile(r"\bMarked as Permit Issued on (\d{1,2}/\d{1,2}/\d{4})\b", re.I)
_NO_PRIMARY = re.compile(
    r"\b(?:accessory dwelling|ADU|temporary|foundation only|manufactured dwelling|"
    r"detached garage|detached carport|remodel|tenant improvement|demolition)\b", re.I
)
_BUILDING_USE = {
    "single family dwelling": ("residential", 1),
    "two family dwelling": ("residential", 2),
    "multi-family": ("residential", None),
    "multifamily": ("residential", None),
    "multi-family dwelling": ("residential", None),
    "commercial": ("commercial", None),
}


def _text(tag):
    return " ".join(tag.get_text(" ", strip=True).split())


def _civil_date(value):
    return datetime.strptime(value, "%m/%d/%Y").date()


class _PublicEPermittingCollector:
    source_url = f"https://{_HOST}{_CAP_HOME}?module=Building&TabName=Building"
    freshness_days = 30
    opened_lookback_days = 60
    search_window_days = 15
    max_search_pages = 20
    max_response_bytes = 2_000_000
    building_uses = _BUILDING_USE
    required_description_patterns = {}

    @staticmethod
    def _official(url, path):
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.netloc != _HOST or parts.path != path:
            raise RuntimeError("Unexpected Oregon ePermitting URL")
        return url

    def _request(self, session, method, url, path, **kwargs):
        self._official(url, path)
        response = session.request(method, url, allow_redirects=False, timeout=(10, 25), **kwargs)
        response.raise_for_status()
        self._official(response.url, path)
        if response.status_code != 200 or len(response.content) > self.max_response_bytes:
            raise RuntimeError("Unexpected Oregon ePermitting response")
        return response

    @staticmethod
    def _form_values(form):
        fields = {}
        for tag in form.select("input[name], select[name], textarea[name]"):
            if tag.has_attr("disabled"):
                continue
            kind = tag.get("type", "").casefold()
            if kind in {"button", "file", "image", "reset", "submit"}:
                continue
            if kind in {"radio", "checkbox"} and not tag.has_attr("checked"):
                continue
            if tag.name == "select":
                option = tag.select_one("option[selected]") or tag.select_one("option")
                fields[tag["name"]] = option.get("value", _text(option)) if option else ""
            elif tag.name == "textarea":
                fields[tag["name"]] = tag.get_text()
            else:
                fields[tag["name"]] = tag.get("value", "")
        return fields

    def _post_form(self, session, response, event, updates=None):
        document = BeautifulSoup(response.text, "html.parser")
        form = document.select_one("form#aspnetForm")
        if not form:
            raise RuntimeError("Oregon ePermitting public search form is missing")
        fields = self._form_values(form)
        if not fields.get("__VIEWSTATE"):
            raise RuntimeError("Oregon ePermitting public search state is missing")
        for ending, value in (updates or {}).items():
            names = [name for name in fields if name.endswith("$" + ending)]
            if len(names) != 1:
                raise RuntimeError("Oregon ePermitting public search input is missing")
            fields[names[0]] = value
        fields.update(__EVENTTARGET=event, __EVENTARGUMENT="")
        target = urljoin(response.url, form.get("action", ""))
        return self._request(session, "POST", target, _CAP_HOME,
                             data=fields, headers={"Referer": response.url})

    def _search_rows(self, document, result_url, start, end):
        grid = document.find("table", id=_GRID)
        if not grid:
            raise RuntimeError("Oregon ePermitting public result table is missing")
        headings = [_text(cell) for cell in grid.find_all("th")]
        if not {"Permit/Application Number", "Status", "Agency", "Opened"} <= set(headings):
            raise RuntimeError("Oregon ePermitting result column labels changed")
        rows = []
        for row in grid.find_all("tr"):
            if row.find_parent("table") is not grid:
                continue
            cells = row.find_all("td", recursive=False)
            if len(cells) != 10:
                continue
            number, status, permit_type, agency = (_text(cells[i]) for i in (2, 3, 4, 5))
            if not number:
                raise RuntimeError("Oregon ePermitting public result lacks an identifier")
            permit_number = _NUMBER.fullmatch(number)
            selected = bool(permit_number and permit_number[1] == self.issuer_code and agency == self.agency_code)
            item = SimpleNamespace(number=number, selected=selected)
            if selected:
                opened = _civil_date(_text(cells[7]))
                if not start <= opened <= end:
                    raise RuntimeError(f"{self.name} opened date is outside the verified search window")
                link = cells[2].find("a", href=True)
                if not link:
                    raise RuntimeError(f"{self.name} primary structural record has no public detail link")
                url = self._official(urljoin(result_url, link["href"]), _CAP_DETAIL)
                args = parse_qs(urlsplit(url).query)
                if args.get("agencyCode") != [self.agency_code] or args.get("Module") != ["Building"]:
                    raise RuntimeError(f"{self.name} detail link does not identify the expected issuing authority")
                item = SimpleNamespace(number=number, selected=True, opened=opened, status=status,
                                       permit_type=permit_type, address=_text(cells[9]), url=url)
            rows.append(item)
        return rows

    def _window(self, session, start, end):
        home = self._request(session, "GET", self.source_url, _CAP_HOME)
        response = self._post_form(session, home, _SEARCH, {
            "txtGSCity": self.search_city, "txtGSStartDate": start.strftime("%m/%d/%Y"),
            "txtGSEndDate": end.strftime("%m/%d/%Y"),
        })
        seen = {}
        total = None
        for _ in range(self.max_search_pages):
            document = BeautifulSoup(response.text, "html.parser")
            counts = {tuple(map(int, match)) for match in _COUNT.findall(_text(document))}
            if not counts and re.search(r"\b(?:no records found|your search did not return any results)\b",
                                        _text(document), re.I):
                if seen:
                    raise RuntimeError(f"{self.name} pagination lost earlier public results")
                return []
            if len(counts) != 1:
                raise RuntimeError(f"{self.name} result count is missing or ambiguous")
            first, last, reported_total = counts.pop()
            if total is None:
                total = reported_total
            rows = self._search_rows(document, response.url, start, end)
            if first != len(seen) + 1 or total != reported_total or len(rows) != last - first + 1:
                raise RuntimeError(f"{self.name} page rows do not reconcile to the public result count")
            for item in rows:
                if item.number in seen:
                    raise RuntimeError(f"{self.name} public paging repeated a record")
                seen[item.number] = item
            if last == total:
                return list(seen.values())
            controls = {a.get("href") for a in document.find_all("a", href=True) if _text(a) == "Next >"}
            action = _PAGING.fullmatch(next(iter(controls))) if len(controls) == 1 else None
            if not action:
                raise RuntimeError(f"{self.name} public Next control is unavailable")
            response = self._post_form(session, response, action[1])
        raise RuntimeError(f"{self.name} public result limit exceeded; coverage retained")

    def _property(self, document, name, *, optional=False):
        pattern = re.compile(rf"^\s*{re.escape(name)}:\s*$")
        matches = document.find_all(string=pattern)
        if not matches and optional:
            return None
        if len(matches) != 1:
            raise RuntimeError(f"{self.name} public detail lacks a unique {name}")
        if name == "Project Description":
            label = matches[0].parent
            heading = label if label.name == "h1" else label.find_parent("h1")
            value = heading.find_next_sibling("span") if heading else None
            return _text(value) if value else None
        return _text(matches[0].parent.parent).removeprefix(name + ":").strip()

    def _issue_date(self, markup):
        workflow = BeautifulSoup(markup, "html.parser")
        headers = workflow.find_all(string=re.compile(r"^\s*Permit Issuance\s*$"))
        if not headers:
            return None
        if len(headers) != 1 or not headers[0].parent.find_parent("tr"):
            raise RuntimeError(f"{self.name} permit issuance task is ambiguous")
        task = headers[0].parent.find_parent("tr").find_next_sibling("tr")
        dates = {_civil_date(value) for value in _ISSUED.findall(_text(task))} if task else set()
        if len(dates) > 1:
            raise RuntimeError(f"{self.name} permit has conflicting official issuance events")
        return next(iter(dates), None)

    def _record_matches(self, document, number):
        return bool(re.search(rf"\bRecord\s+{re.escape(number)}\b", _text(document)))

    def _permit(self, session, record, today):
        detail = self._request(session, "GET", record.url, _CAP_DETAIL)
        document = BeautifulSoup(detail.text, "html.parser")
        if not self._record_matches(document, record.number):
            raise RuntimeError(f"{self.name} public detail does not match the search permit")
        work = self._property(document, "Type of Work")
        use = self._property(document, "Category of Construction")
        family = self.building_uses.get(use.casefold())
        if work.casefold() != "new" or not family:
            return None
        desc = self._property(document, "Project Description", optional=True)
        if not desc:
            raise RuntimeError(f"{self.name} new primary record lacks its public work description")
        work_pattern = self.required_description_patterns.get(use.casefold())
        if _NO_PRIMARY.search(desc) or (work_pattern and not work_pattern.search(desc)):
            return None
        workflow = self._request(session, "POST", f"https://{_HOST}{_CAP_DETAIL}/GetProcessingData",
                                 _CAP_DETAIL + "/GetProcessingData",
                                 json={"agencyCode": self.agency_code, "moduleName": "Building"},
                                 headers={"Referer": detail.url, "Origin": f"https://{_HOST}",
                                          "Accept": "application/json"})
        markup = workflow.json().get("d")
        if not isinstance(markup, str):
            raise RuntimeError(f"{self.name} public workflow response changed")
        issued = self._issue_date(markup)
        if not issued:
            if record.status == "Permit Issued":
                raise RuntimeError(f"{self.name} issued status lacks its official issuance event")
            return None
        if not record.opened <= issued <= today:
            raise RuntimeError(f"{self.name} issuance date conflicts with record opening or refresh date")
        report_kind, units = family
        return Permit(
            state="OR", jurisdiction=self.name, permit_number=record.number, issued_date=issued.isoformat(),
            permit_type=record.permit_type, building_use=use, project_name=desc, address=record.address,
            units=units, status=record.status, source_name=self.source_name,
            source_url=record.url, raw={
                "work_proposed": "New", "type_of_use": use, "report_kind": report_kind,
                "source_building_family_authoritative": True, "source_new_construction_subtype": True,
                "source_issued_validated": True, "issuing_agency_code": self.issuer_code,
                "official_opened_date": record.opened.isoformat(),
                "source_event": "Permit Issuance: Permit Issued",
            },
        )

    def collect(self, session=None, today=None):
        today = today or date.today()
        if session is None:
            with new_session() as public_session:
                return self.collect(public_session, today)
        start = today - timedelta(days=self.opened_lookback_days - 1)
        cursor = start
        permits = {}
        scanned = set()
        while cursor <= today:
            end = min(cursor + timedelta(days=self.search_window_days - 1), today)
            for entry in self._window(session, cursor, end):
                if entry.number in scanned:
                    raise RuntimeError(f"{self.name} record appeared in overlapping opened-date results")
                scanned.add(entry.number)
                if entry.selected:
                    permit = self._permit(session, entry, today)
                    if permit:
                        permits[permit.key] = permit
            cursor = end + timedelta(days=1)
        return CollectionResult(
            self.name,
            sorted(permits.values(), key=lambda p: (p.issued_date, p.permit_number), reverse=True),
            self.source_url,
            f"{self.authority_name} issuer {self.issuer_code} new primary buildings with a verified Permit Issued event. "
            f"Public candidate coverage is limited to records opened {start} through {today} "
            f"({len(scanned)} result identities reconciled before issuer/scope filtering). "
            "Issuance date comes from the public workflow. Older applications issued later may fall outside this opening window."
            f"{self.geographic_coverage}",
        )


class OntarioCollector(_PublicEPermittingCollector):
    name = "Ontario"
    search_city = "Ontario"
    agency_code = "ONTARIO"
    issuer_code = "653"
    authority_name = "City of Ontario"
    source_name = "City of Ontario, Oregon ePermitting"
    geographic_coverage = ""


class LaGrandeCollector(_PublicEPermittingCollector):
    name = "La Grande"
    search_city = "La Grande"
    agency_code = "LAGRANDE"
    issuer_code = "489"
    authority_name = "City of La Grande/Union County Building Division"
    source_name = "City of La Grande/Union County Building Division, Oregon ePermitting"
    geographic_coverage = " Coverage describes the La Grande jobsite-city search. Other Union County places require separate checks."


class BakerCityCollector(_PublicEPermittingCollector):
    name = "Baker City"
    search_city = "Baker City"
    agency_code = "BAKER_CITY"
    issuer_code = "124"
    authority_name = "Baker City/Baker County Building Department"
    source_name = "Baker City/Baker County Building Department, Oregon ePermitting"
    building_uses = _BUILDING_USE | {"industrial": ("commercial", None)}
    required_description_patterns = {"industrial": re.compile(r"\b(?:shell|building)\b", re.I)}
    geographic_coverage = " Coverage describes the Baker City jobsite-city search within a countywide issuing program."

    def _record_matches(self, document, number):
        record_label = document.find("span", id="ctl00_PlaceHolderMain_lblPermitNumber")
        return record_label is not None and _text(record_label) == number

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import re
from urllib.parse import urlencode

import requests

from .base import CollectionResult, new_session
from ..models import Permit


class MedfordCollector:
    name = "Medford"
    freshness_days = 14
    lookback_days = 45
    page_size = 100
    gis = "https://maps.medfordmaps.org/arcgis/rest/services"
    source_url = f"{gis}/Public/HousingProduction_Service/FeatureServer/1"
    trakit_url = f"{gis}/TRAKiTExport/TRAKiTPermits_service/FeatureServer/1"
    evidence_fields = (
        "PERMIT_NO", "issued", "site_addr", "permitsubtype",
        "status_1", "HOUSING_TYPE", "HOUSING_UNITS",
    )
    housing_fields = (
        "ObjectID", "site_city", "permittype", "description", *evidence_fields,
    )
    trakit_fields = (
        "OBJECTID", "PERMIT_NO", "ISSUED", "SITE_ADDR", "SITE_CITY", "SITE_STATE",
        "PermitType", "PermitSubType", "STATUS", "PARENT_PERMIT_NO",
    )
    issued_statuses = {"ISSUED", "REVISED", "C OF O ISSUED", "FINALED", "FINAL"}
    subtypes = {
        "SFR": ("SFR DETACHED", "Single-family detached", 1),
        "SFR ATTACHED": ("TOWNHOUSE", "Townhouse", 1),
        "DUPLEX": ("DUPLEX", "Duplex", 2),
    }

    def collect(
        self,
        session: requests.Session | None = None,
        *,
        start: date | None = None,
        through: date | None = None,
    ) -> CollectionResult:
        session = session or new_session()
        through = through or date.today()
        start = start or through - timedelta(days=self.lookback_days - 1)
        if start > through:
            raise ValueError("Medford start date must be on or before the end date")
        end = through + timedelta(days=1)
        housing = self._complete_rows(
            session, self.source_url, self.housing_fields,
            f"issued >= DATE '{start}' AND issued < DATE '{end}' AND permittype = 'RESIDENTIAL NEW'",
        )
        trakit = self._complete_rows(
            session, self.trakit_url, self.trakit_fields,
            f"ISSUED >= DATE '{start}' AND ISSUED < DATE '{end}' AND PermitType = 'RESIDENTIAL NEW'",
        )
        if bool(housing) != bool(trakit):
            raise RuntimeError("One Medford official residential permit layer was unexpectedly empty")

        housing_by_number = self._by_number(housing, self.housing_fields[0])
        trakit_by_number = self._by_number(trakit, self.trakit_fields[0])
        permits = []
        for number in sorted(housing_by_number.keys() & trakit_by_number.keys()):
            permit = self._permit(housing_by_number[number], trakit_by_number[number], start, through)
            if permit:
                permits.append(permit)

        missing_housing = len(trakit_by_number.keys() - housing_by_number.keys())
        missing_trakit = len(housing_by_number.keys() - trakit_by_number.keys())
        return CollectionResult(
            self.name, permits, self.source_url,
            f"Official City of Medford Housing Production and TRAKiT, issued {start} through {through}. "
            f"Reconciled {len(housing)} Housing Production and {len(trakit)} TRAKiT new-residential rows. "
            f"{missing_trakit} Housing Production and {missing_housing} TRAKiT permits lacked a cross-check. "
            "Published coverage is cross-verified new detached homes, townhomes and duplexes only. "
            "Data supplied by the City of Medford.",
        )

    def _complete_rows(
        self, session: requests.Session, url: str, fields: tuple[str, ...], where: str
    ) -> list[dict]:
        count = self._query(session, url, where=where, returnCountOnly="true").get("count")
        identities = self._query(session, url, where=where, returnIdsOnly="true")
        object_ids = identities.get("objectIds")
        object_field = fields[0]
        if (
            type(count) is not int or identities.get("objectIdFieldName") != object_field
            or not isinstance(object_ids, list) or any(type(value) is not int for value in object_ids)
            or len(set(object_ids)) != count or len(object_ids) != count
        ):
            raise RuntimeError("Medford ArcGIS count did not match its unique object IDs")
        object_ids.sort()
        rows = []
        for offset in range(0, count, self.page_size):
            batch = object_ids[offset:offset + self.page_size]
            data = self._query(
                session, url, where=where, objectIds=",".join(map(str, batch)),
                outFields=",".join(fields), returnGeometry="false",
            )
            features = data.get("features")
            if not isinstance(features, list):
                raise RuntimeError("Medford ArcGIS features are missing")
            page = [feature.get("attributes") for feature in features if isinstance(feature, dict)]
            if (
                len(page) != len(batch)
                or any(not isinstance(row, dict) or not set(fields) <= row.keys() for row in page)
                or {row[object_field] for row in page} != set(batch)
            ):
                raise RuntimeError("Medford ArcGIS page did not match the requested object IDs or fields")
            rows.extend(page)
        return rows

    @staticmethod
    def _query(session: requests.Session, url: str, **params) -> dict:
        response = session.get(f"{url}/query", params={"f": "json", **params}, timeout=35)
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict) or payload.get("error") or payload.get("exceededTransferLimit"):
            raise RuntimeError("Medford ArcGIS returned an error or incomplete query")
        return payload

    @staticmethod
    def _by_number(rows: list[dict], object_field: str) -> dict[str, dict]:
        unique = {}
        for row in rows:
            number = row["PERMIT_NO"]
            if not isinstance(number, str) or not re.fullmatch(r"BRNW\d{2}-\d{5}", number):
                raise RuntimeError("Medford new residential record has no recognized permit number")
            previous = unique.get(number)
            if previous and any(previous[field] != value for field, value in row.items() if field != object_field):
                raise RuntimeError(f"Medford ArcGIS returned conflicting rows for {number}")
            unique[number] = row
        return unique

    def _permit(self, housing: dict, trakit: dict, start: date, through: date) -> Permit | None:
        subtype = housing["permitsubtype"]
        if subtype not in self.subtypes:
            return None
        use, building_use, units = self.subtypes[subtype]
        if (
            housing["HOUSING_TYPE"] != use or housing["HOUSING_UNITS"] != units
            or housing["site_city"] != "MEDFORD" or trakit["SITE_CITY"] != "MEDFORD"
            or trakit["SITE_STATE"] != "OR" or trakit["PARENT_PERMIT_NO"]
            or housing["status_1"] not in self.issued_statuses or trakit["STATUS"] not in self.issued_statuses
        ):
            return None

        number = housing["PERMIT_NO"]
        site = " ".join((housing["site_addr"] or "").split())
        if (
            not site or site.upper() != " ".join((trakit["SITE_ADDR"] or "").upper().split())
            or trakit["PermitSubType"] != subtype or housing["permittype"] != "RESIDENTIAL NEW"
            or trakit["PermitType"] != "RESIDENTIAL NEW"
            or type(housing["issued"]) is not int or type(trakit["ISSUED"]) is not int
        ):
            raise RuntimeError(f"Medford official new-dwelling fields do not reconcile for {number}")
        # TRAKiT publishes official calendar dates as UTC midnight. The housing layer
        # stores Pacific midnight as 07:00 or 08:00 UTC on the same calendar day.
        housing_timestamp = datetime.fromtimestamp(housing["issued"] / 1000, timezone.utc)
        trakit_timestamp = datetime.fromtimestamp(trakit["ISSUED"] / 1000, timezone.utc)
        issued = trakit_timestamp.date()
        if (
            trakit_timestamp != datetime.combine(issued, datetime.min.time(), timezone.utc)
            or housing_timestamp not in {trakit_timestamp + timedelta(hours=hour) for hour in (7, 8)}
            or not start <= issued <= through
        ):
            raise RuntimeError(f"Medford official issue dates do not reconcile for {number}")

        evidence = urlencode({
            "where": f"PERMIT_NO = '{number}'",
            "outFields": ",".join(self.evidence_fields),
            "returnGeometry": "false",
            "f": "html",
        })
        description = " ".join((housing["description"] or "").split())
        return Permit(
            state="OR",
            jurisdiction=self.name,
            permit_number=number,
            issued_date=issued.isoformat(),
            permit_type=f"{building_use} / New",
            building_use=building_use,
            project_name=description or f"New {building_use.lower()}",
            address=f"{site}, Medford, OR",
            units=units,
            status=housing["status_1"],
            source_name="City of Medford Housing Production",
            source_url=f"{self.source_url}/query?{evidence}",
            raw={
                "report_kind": "residential",
                "work_proposed": "New",
                "type_of_use": building_use,
                "description": description,
                "source_new_construction_subtype": True,
                "source_building_family_authoritative": True,
                "source_issue_date_authoritative": True,
                "issue_date_evidence": "City of Medford Housing Production and TRAKiT",
                "source_license": "CC BY 4.0",
            },
        )

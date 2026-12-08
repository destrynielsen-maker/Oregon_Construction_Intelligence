from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import re
from urllib.parse import urlencode

import requests

from .base import CollectionResult, new_session
from ..models import Permit


class SalemCollector:
    name = "Salem"
    freshness_days = 10
    lookback_days = 45
    page_size = 100
    source_url = "https://services.arcgis.com/kIA6yS9KDGqZL7U3/arcgis/rest/services/Structure_Permits/FeatureServer/0"
    query_url = f"{source_url}/query"
    evidence_fields = (
        "FOLDERNUMBER", "PROPERTYADDRESS", "ISSUEDDATE", "SUBDESCRIPTION",
        "WORKDESCRIPTION", "STATUS", "FOLDERDESCRIPTION",
    )
    fields = ("OBJECTID", "FOLDERRSN", "FOLDERREVISION", *evidence_fields)
    residential_uses = {"Single Family", "Duplex"}
    large_building_uses = {"Commercial", "Multi Family"}
    permit_number = re.compile(r"\d{2}-\d{6}-(?:BP|DW)")
    primary_building = re.compile(
        r"\bnew (?:[\w/-]+ ){0,5}(?:pad building|commercial building|industrial building|"
        r"office building|retail building|school building|apartment building|"
        r"multi[- ]family building|warehouse|hotel)\b",
        re.I,
    )

    def collect(
        self, session: requests.Session | None = None, *, through: date | None = None
    ) -> CollectionResult:
        session = session or new_session()
        through = through or date.today()
        start = through - timedelta(days=self.lookback_days - 1)
        end = through + timedelta(days=1)
        where = (
            f"ISSUEDDATE >= TIMESTAMP '{start} 00:00:00' AND "
            f"ISSUEDDATE < TIMESTAMP '{end} 00:00:00' AND WORKDESCRIPTION = 'New'"
        )
        payload = self._query(session, where=where, returnIdsOnly="true")
        object_ids = payload.get("objectIds")
        if (
            payload.get("objectIdFieldName") != "OBJECTID"
            or not isinstance(object_ids, list)
            or any(type(value) is not int for value in object_ids)
            or len(set(object_ids)) != len(object_ids)
        ):
            raise RuntimeError("Salem ArcGIS could not enumerate unique structure permit row IDs")

        permits: dict[str, Permit] = {}
        object_ids.sort()
        for offset in range(0, len(object_ids), self.page_size):
            batch = object_ids[offset:offset + self.page_size]
            page = self._query(
                session,
                objectIds=",".join(map(str, batch)),
                outFields=",".join(self.fields),
                returnGeometry="false",
            )
            rows = self._rows(page, batch)
            for row in rows:
                permit = self._permit(row, start, through)
                if permit is None:
                    continue
                previous = permits.get(permit.key)
                if previous and previous != permit:
                    raise RuntimeError(f"Salem ArcGIS returned conflicting records for {permit.permit_number}")
                permits[permit.key] = permit

        return CollectionResult(
            self.name,
            list(permits.values()),
            self.source_url,
            f"Official City of Salem Structure Permits, issued {start} through {through}. "
            f"Reconciled {len(object_ids)} New structure rows. "
            "Coverage is primary dwellings and clearly described primary buildings. "
            "The layer does not supply contractor, valuation, or unit counts.",
        )

    @classmethod
    def _query(cls, session: requests.Session, **params) -> dict:
        response = session.get(cls.query_url, params={"f": "json", **params}, timeout=40)
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict) or payload.get("error") or payload.get("exceededTransferLimit"):
            raise RuntimeError("Salem ArcGIS returned an error or incomplete query")
        return payload

    @classmethod
    def _rows(cls, page: dict, batch: list[int]) -> list[dict]:
        features = page.get("features")
        if not isinstance(features, list):
            raise RuntimeError("Salem ArcGIS structure permit features are missing")
        rows = [feature.get("attributes") for feature in features if isinstance(feature, dict)]
        if (
            len(rows) != len(batch)
            or any(not isinstance(row, dict) or not set(cls.fields) <= row.keys() for row in rows)
            or {row["OBJECTID"] for row in rows} != set(batch)
        ):
            raise RuntimeError("Salem ArcGIS structure permit batch did not match the requested row IDs or fields")
        return rows

    @classmethod
    def _permit(cls, row: dict, start: date, through: date) -> Permit | None:
        issued_ms = row["ISSUEDDATE"]
        if type(issued_ms) is not int:
            raise RuntimeError("Salem ArcGIS New structure record has no official issue timestamp")
        issued = datetime.fromtimestamp(issued_ms / 1000, timezone.utc).date()
        if not start <= issued <= through or row["WORKDESCRIPTION"] != "New":
            raise RuntimeError("Salem ArcGIS New structure record fell outside the requested issuance scope")

        use = row["SUBDESCRIPTION"]
        description = " ".join((row["FOLDERDESCRIPTION"] or "").split())
        if row["FOLDERREVISION"] != "00":
            return None
        residential = use in cls.residential_uses
        if not residential and not (use in cls.large_building_uses and cls.primary_building.search(description)):
            return None

        number = row["FOLDERNUMBER"] or ""
        address = row["PROPERTYADDRESS"] or ""
        folder = row["FOLDERRSN"]
        if not cls.permit_number.fullmatch(number) or not address.strip() or type(folder) is not int or folder <= 0:
            raise RuntimeError("Salem ArcGIS primary building is missing a valid permit number, jobsite, or case link")

        evidence = urlencode({
            "where": f"FOLDERRSN = {folder}",
            "outFields": ",".join(cls.evidence_fields),
            "returnGeometry": "false",
            "f": "html",
        })
        return Permit(
            state="OR",
            jurisdiction=cls.name,
            permit_number=number,
            issued_date=issued.isoformat(),
            permit_type=f"{use} / New",
            building_use=use,
            project_name=description or None,
            address=f"{address.strip()}, Salem, OR",
            status=row["STATUS"],
            source_name="City of Salem Structure Permits",
            source_url=f"{cls.query_url}?{evidence}",
            raw={
                "report_kind": "residential" if residential else "commercial",
                "work_proposed": "New",
                "type_of_use": use,
                "description": description,
                "source_new_construction_subtype": True,
                "source_building_family_authoritative": True,
                "source_issue_date_authoritative": True,
            },
        )

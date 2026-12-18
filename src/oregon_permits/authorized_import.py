"""Review an authorized local report while leaving collection and publication unchanged."""

import argparse
from calendar import monthrange
from datetime import date, datetime
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit
from zipfile import BadZipFile
from xml.etree.ElementTree import ParseError
import csv

from .classify import classify_permit
from .models import Permit
from .report_spreadsheet import excel_date, report_sheet


MAX_FILE = 16_000_000
REQUIRED_COLUMNS = {"permit_number", "issued_date", "permit_type", "address"}
OPTIONAL_COLUMNS = {"issuer", "status", "opened_date", "building_use", "description", "work_type", "units", "contractor"}
REVIEW_FIELDS = ("issued_date", "address", "permit_type", "building_use", "project_name", "units", "contractor", "status")
LAYOUTS = {"csv": ".csv", "xlsx": ".xlsx", "malheur-monthly-pdf": ".pdf"}


# Only the STR/DWL codes established by the Ontario and Pendleton collectors.
# An ID can contradict the manifest. It cannot supply an issuing authority.
_EPERMITTING_ISSUERS = {
    "124": {"Baker City", "Baker County"},
    "489": {"La Grande", "Union County"},
    "653": {"Ontario"},
    "673": {"Pendleton"},
}
_KNOWN_ISSUERS = {name.casefold() for names in _EPERMITTING_ISSUERS.values() for name in names}


def _check_issuer_code(number, issuer):
    match = re.fullmatch(r"([0-9]{3})-[0-9]{2}-[0-9]{6}-(?:STR|DWL)", number, re.IGNORECASE)
    if not match:
        return
    permitted = _EPERMITTING_ISSUERS.get(match[1])
    if permitted is None and issuer.strip().casefold() not in _KNOWN_ISSUERS:
        return
    if not permitted or issuer not in permitted:
        raise ValueError("permit code conflicts with verified issuer")


def _iso_day(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("report period must use YYYY-MM-DD")
    return date.fromisoformat(value)


def _check_manifest(manifest, data, today):
    if not isinstance(manifest, dict):
        raise ValueError("manifest must be a JSON object")
    for field in ("agency", "geographic_scope", "delivered_at", "delivery_reference", "access_conditions", "evidence_url"):
        if not isinstance(manifest.get(field), str) or not manifest[field].strip():
            raise ValueError(f"manifest requires {field}")
    delivered = datetime.fromisoformat(manifest["delivered_at"])
    if delivered.utcoffset() is None:
        raise ValueError("delivery timestamp requires a timezone")
    url = urlsplit(manifest["evidence_url"])
    if url.scheme != "https" or not url.hostname or url.username is not None or url.password is not None or url.query or url.fragment:
        raise ValueError("evidence URL must be an approved public HTTPS link without credentials, a query or a fragment")
    digest = hashlib.sha256(data).hexdigest()
    if manifest.get("sha256") != digest:
        raise ValueError("file bytes do not match the manifest SHA-256")
    start, end = map(_iso_day, (manifest.get("period_start"), manifest.get("period_end")))
    if start > end or end > today:
        raise ValueError("report period is reversed or ends in the future")
    expected = manifest.get("expected_rows")
    if expected is not None and (type(expected) is not int or not 0 <= expected <= 100_000):
        raise ValueError("expected_rows must be the independently verified report count")
    if manifest.get("layout") not in LAYOUTS or manifest.get("date_basis") != "original_official_issue":
        raise ValueError("an approved layout and original official issue-date basis are required")
    if manifest.get("date_format", "%Y-%m-%d") not in {"%Y-%m-%d", "%m/%d/%Y"}:
        raise ValueError("date_format must specify a full year, month and day")
    return start, end, expected


def _text(value, field):
    if not isinstance(value, str):
        raise ValueError(f"{field} must be text without formulas or cell errors")
    return value.strip()


def _day(value, day_format, epoch_1904):
    try:
        if isinstance(value, float):
            return excel_date(value, epoch_1904)
        return datetime.strptime(_text(value, "date"), day_format).date()
    except (ValueError, OverflowError) as exc:
        raise ValueError("missing or invalid official calendar date") from exc


def _permit(cells, manifest, start, end, epoch_1904):
    number = _text(cells["permit_number"], "permit number")
    address = _text(cells["address"], "address")
    permit_type = _text(cells["permit_type"], "permit type")
    if not number or not address or not permit_type:
        raise ValueError("missing permit ID, jobsite or permit type")
    if "issuer" in cells:
        issuer = manifest["issuers"].get(_text(cells["issuer"], "issuer"))
    else:
        issuer = manifest["fixed_issuer"]
    if not issuer:
        raise ValueError("issuer did not match a verified authority")
    _check_issuer_code(number, issuer)
    day_format = manifest.get("date_format", "%Y-%m-%d")
    issued = _day(cells["issued_date"], day_format, epoch_1904)
    if not start <= issued <= end:
        raise ValueError("original issue date falls outside the declared report period")
    status = _text(cells["status"], "status") if "status" in cells else None
    if "status" in cells and status not in manifest["issued_statuses"]:
        raise ValueError("status is outside the approved issued values")
    opened = cells.get("opened_date", "")
    opened = _day(opened, day_format, epoch_1904) if opened != "" else None
    if opened and opened > issued:
        raise ValueError("application opened after the original issue date")
    units = cells.get("units", "")
    if units != "":
        try:
            value = float(units)
        except (ValueError, TypeError):
            value = -1
        if not math.isfinite(value) or not value.is_integer() or not 0 <= value <= 1_000_000:
            raise ValueError("unit count must be a nonnegative integer")
        units = int(value)
    use = _text(cells.get("building_use", ""), "building use")
    description = _text(cells.get("description", ""), "description")
    work = _text(cells.get("work_type", ""), "work type")
    contractor = _text(cells.get("contractor", ""), "contractor")
    return classify_permit(Permit(
        state="OR", jurisdiction=issuer, permit_number=number, issued_date=issued.isoformat(),
        permit_type=permit_type, building_use=use or None, project_name=description or None, address=address,
        units=None if units == "" else units, contractor=contractor or None, status=status,
        source_name=manifest["agency"], source_url=manifest["evidence_url"],
        raw={"source_issued_validated": True, "work_proposed": work,
             "application_open_date": opened.isoformat() if opened else None},
    ))


def _tabular(content, manifest, start, end):
    columns = manifest.get("columns")
    if not isinstance(columns, dict) or not REQUIRED_COLUMNS <= columns.keys() <= REQUIRED_COLUMNS | OPTIONAL_COLUMNS:
        raise ValueError("column mapping lacks required fields or names unsupported fields")
    if any(not isinstance(name, str) or not name for name in columns.values()) or len(set(columns.values())) != len(columns):
        raise ValueError("column mappings must name distinct report headers")
    issuers = manifest.get("issuers")
    fixed_issuer = manifest.get("fixed_issuer")
    if "issuer" in columns:
        if fixed_issuer or not isinstance(issuers, dict) or not issuers or any(
            not isinstance(name, str) or not name.strip() for name in (*issuers, *issuers.values())
        ):
            raise ValueError("issuer column requires an explicit map to verified authorities")
    elif not isinstance(fixed_issuer, str) or not fixed_issuer.strip() or issuers:
        raise ValueError("report without an issuer column requires a verified single issuer")
    if "status" in columns:
        statuses = manifest.get("issued_statuses")
        if not isinstance(statuses, list) or not statuses or any(not isinstance(s, str) or not s for s in statuses):
            raise ValueError("mixed reports require explicit accepted issued statuses")
    elif manifest.get("issued_only") is not True:
        raise ValueError("report without status must be explicitly confirmed as issued-only")
    rows = iter(report_sheet(content, manifest["layout"], manifest.get("sheet")))
    header_row = manifest.get("header_row", 1)
    if type(header_row) is not int or not 1 <= header_row <= 100:
        raise ValueError("header_row must identify an exact report row from 1 through 100")
    header = next((raw for line, raw, _ in rows if line == header_row), None)
    if header is None:
        raise ValueError("report header row is missing")
    header = [_text(value, "header") for value in header]
    populated = [name for name in header if name]
    if len(set(populated)) != len(populated) or not set(columns.values()) <= set(populated):
        raise ValueError("report has duplicate headers or unmapped required columns")
    indexes = {key: header.index(name) for key, name in columns.items()}
    accepted, rejected = [], []
    inspected = 0
    for line, values, epoch_1904 in rows:
        if all(value == "" for value in values):
            continue
        inspected += 1
        if inspected > 100_000:
            raise ValueError("too many rows for the declared report")
        if any(value != "" for value in values[len(header):]):
            rejected.append({"row": line, "reason": "row exceeds the report schema"})
            continue
        cells = {key: values[index] if index < len(values) else "" for key, index in indexes.items()}
        try:
            accepted.append((line, _permit(cells, manifest, start, end, epoch_1904)))
        except (ValueError, OverflowError) as exc:
            rejected.append({"row": line, "reason": str(exc)})
    return accepted, rejected, inspected


def _malheur_pdf(content, manifest, start, end):
    from .collectors.malheur import MalheurCollector

    if manifest.get("fixed_issuer") != "Malheur County" or manifest.get("columns") or manifest.get("issuers"):
        raise ValueError("the verified PDF layout is specific to Malheur County issuer 541")
    if start.day != 1 or end != date(start.year, start.month, monthrange(start.year, start.month)[1]):
        raise ValueError("Malheur PDF must cover exactly one calendar month")
    permits, inspected, _ = MalheurCollector()._parse(content, manifest["evidence_url"], start)
    for permit in permits:
        # The monthly register verifies the issue event. It has no current status column.
        permit.status = None
    return [(permit.raw["source_page"], classify_permit(permit)) for permit in permits], [], inspected


def preview(content, manifest, existing, today=None):
    """Return a deterministic review with no network, ledger writes or publication."""
    if len(content) > MAX_FILE:
        raise ValueError("report exceeds the review size limit")
    start, end, expected = _check_manifest(manifest, content, today or date.today())
    if manifest["layout"] == "malheur-monthly-pdf":
        rows, rejected, inspected = _malheur_pdf(content, manifest, start, end)
    else:
        rows, rejected, inspected = _tabular(content, manifest, start, end)
    if expected is not None and inspected != expected:
        raise ValueError(f"report has {inspected} data rows and should have {expected}")
    accepted, duplicates, conflicts = {}, 0, set()
    for position, permit in rows:
        prior = accepted.get(permit.key)
        if prior and prior[1].to_dict() != permit.to_dict():
            conflicts.add(permit.key)
            rejected.append({"row": position, "reason": "conflicting duplicate permit identity"})
        elif prior:
            duplicates += 1
        else:
            accepted[permit.key] = position, permit
    additions, corrections, unchanged = [], [], []
    record_evidence = {}
    for key, (position, permit) in sorted(accepted.items()):
        if key in conflicts:
            continue
        evidence = {"file_sha256": manifest["sha256"]}
        if manifest["layout"] == "malheur-monthly-pdf":
            evidence["page"] = position
        else:
            evidence["row"] = position
            if manifest["layout"] == "xlsx":
                evidence["sheet"] = manifest["sheet"]
        record_evidence[key] = evidence
        prior = existing.get(key)
        candidate = permit.to_dict()
        if prior is None:
            additions.append(candidate)
            continue
        before = prior.to_dict()
        changes = {field: {"previous": before[field], "proposed": candidate[field]}
                   for field in REVIEW_FIELDS if candidate[field] is not None and before[field] != candidate[field]}
        if changes:
            corrections.append({"key": key, "changes": changes, "candidate": candidate})
        else:
            unchanged.append(key)
    return {
        "delivery": {key: manifest[key] for key in (
            "agency", "geographic_scope", "delivered_at", "period_start", "period_end", "sha256", "evidence_url")},
        "method": "manual file delivery", "inspected": inspected, "duplicate_rows": duplicates,
        "count_basis": "verified report total" if expected is not None or manifest["layout"].endswith("-pdf")
                       else "observed file rows only",
        "additions": additions, "corrections": corrections, "unchanged_ids": unchanged,
        "record_evidence": record_evidence, "rejected": rejected,
    }


def _ledger(path):
    document = json.loads(path.read_text(encoding="utf-8-sig"))
    rows = document["permits"] if isinstance(document, dict) else document
    if not isinstance(rows, list):
        raise ValueError("ledger must contain an array of permits")
    items = [Permit.from_dict(row) for row in rows]
    result = {item.key: item for item in items}
    if len(result) != len(items):
        raise ValueError("review ledger has duplicate permit identities")
    return result


def _save_evidence(path, data):
    with NamedTemporaryFile(dir=path.parent, delete=False) as provisional:
        temp = Path(provisional.name)
    try:
        temp.write_bytes(data)
        try:
            os.link(temp, path)
        except FileExistsError:
            if path.read_bytes() != data:
                raise ValueError("existing evidence archive content does not match its hash")
    finally:
        temp.unlink()


def _archive(folder, manifest, data):
    folder.mkdir(parents=True, exist_ok=True)
    digest = manifest["sha256"]
    _save_evidence(folder / (digest + LAYOUTS[manifest["layout"]]), data)
    receipt = json.dumps(manifest, sort_keys=True, ensure_ascii=True).encode("utf-8")
    receipt_hash = hashlib.sha256(receipt).hexdigest()
    _save_evidence(folder / f"{digest}-{receipt_hash}.json", receipt)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--ledger", type=Path, required=True, help="read-only accepted Oregon ledger")
    parser.add_argument("--evidence-dir", type=Path, help="private directory for a content-addressed copy")
    args = parser.parse_args(argv)
    try:
        manifest = json.loads(args.manifest.read_text(encoding="utf-8-sig"))
        if not isinstance(manifest, dict):
            raise ValueError("manifest must be a JSON object")
        if args.file.suffix.lower() != LAYOUTS.get(manifest.get("layout")):
            raise ValueError("file suffix does not match the reviewed layout")
        with args.file.open("rb") as source:
            data = source.read(MAX_FILE + 1)
        output = preview(data, manifest, _ledger(args.ledger))
        if args.evidence_dir:
            _archive(args.evidence_dir, manifest, data)
        print(json.dumps(output, indent=2, ensure_ascii=True, allow_nan=False))
        return 2 if output["rejected"] else 0
    except (OSError, ValueError, RuntimeError, StopIteration, KeyError, TypeError, IndexError, ParseError, BadZipFile, csv.Error) as exc:
        print(f"Import review failed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

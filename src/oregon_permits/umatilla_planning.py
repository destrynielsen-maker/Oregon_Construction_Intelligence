"""Publish reviewed City of Umatilla Planning Commission observations."""
import csv
from datetime import date, datetime
from html import escape
import json
from pathlib import Path
import re
from urllib.parse import urlsplit


ISSUER = "City of Umatilla"
INDEX = "https://umatilla.civicweb.net/Portal/MeetingTypeList.aspx"
STEM = "umatilla-city-planning"
TITLE = "City of Umatilla development planning"
INTAKE = Path(__file__).resolve().parents[2] / "data" / "umatilla-city-planning-intake.json"
NEXT_EDITION = {
    "date": None,
    "label": "Published November 24 Commission minutes or the next Commission packet",
    "official_url": "https://umatilla.civicweb.net/Portal/MeetingInformation.aspx?Id=2291",
}
DOCKET = "conditional_use_docketed"
STAGES = {
    "conditional_use_approved": "Planning Commission approved conditional use",
    DOCKET: "Conditional-use hearing on agenda. Outcome unverified.",
}
EVIDENCE = (
    ("official_evidence_url", "official_document_sha256", "Official action or agenda"),
    ("official_scope_url", "official_scope_sha256", "Official case details"),
    ("official_confirmation_url", "official_confirmation_sha256", "Minutes approval"),
    ("official_plan_url", "official_plan_sha256", "Concept plan"),
)
FIELDS = (
    "key", "case_key", "record_kind", "issuer", "city", "county", "case_id", "project_name", "project_type",
    "stage", "event_date", "confirmed_action_date", "site", "parcel", "summary",
    *(field for url, sha, _ in EVIDENCE for field in (url, sha)),
)


def packet_hashes(records):
    """Return exact official files represented by the reviewed page links."""
    documents = {}
    for record in records:
        for url_field, hash_field, _ in EVIDENCE:
            url, digest = record[url_field], record[hash_field]
            if url_field in ("official_confirmation_url", "official_plan_url") and not url and not digest:
                continue
            packet = urlsplit(url)
            if (
                packet.scheme != "https" or packet.netloc != "umatilla.civicweb.net" or packet.query
                or not re.fullmatch(r"/document/[1-9][0-9]*", packet.path)
                or not re.fullmatch(r"page=[1-9][0-9]*", packet.fragment)
                or not re.fullmatch(r"[0-9a-f]{64}", digest)
            ):
                raise ValueError(f"Invalid official Umatilla packet evidence for {record['case_id']}")
            file_url = packet._replace(fragment="").geturl()
            if documents.setdefault(file_url, digest) != digest:
                raise ValueError(f"Conflicting official Umatilla packet hash for {file_url}")
    return documents


def reviewed_snapshot(path=INTAKE):
    reviewed_data = json.loads(path.read_text(encoding="utf-8"))
    reviewed = datetime.fromisoformat(reviewed_data["reviewed_at"])
    first = date.fromisoformat(reviewed_data["reviewed_period_start"])
    last = date.fromisoformat(reviewed_data["reviewed_period_end"])
    if reviewed_data["issuer"] != ISSUER or reviewed.tzinfo is None or not first <= last <= reviewed.date():
        raise ValueError("Dated City of Umatilla review required")

    milestones = {}
    for entry in reviewed_data["observations"]:
        case_id, stage = entry["case_id"], entry["stage"]
        event = date.fromisoformat(entry["event_date"])
        if (
            not re.fullmatch(r"CU-[1-9][0-9]*-[0-9]{2}", case_id) or stage not in STAGES
            or not first <= event <= last
            or (stage != DOCKET and not entry["official_confirmation_url"])
            or any(not entry[field].strip() for field in ("project_name", "project_type", "site", "parcel", "summary"))
        ):
            raise ValueError(f"Invalid reviewed Umatilla planning case {case_id}")
        case_key = f"OR:UMATILLA CITY:PLANNING:{case_id}"
        key = f"{case_key}:{event}:{stage}"
        record = {
            **entry, "key": key, "case_key": case_key, "record_kind": "planning", "issuer": ISSUER,
            "city": "Umatilla", "county": "Umatilla County", "stage": STAGES[stage],
            "confirmed_action_date": event.isoformat() if stage != DOCKET else None,
        }
        record.setdefault("official_plan_url", "")
        record.setdefault("official_plan_sha256", "")
        if key in milestones and milestones[key] != record:
            raise ValueError(f"Conflicting Umatilla planning milestone {key}")
        milestones[key] = record

    if not milestones:
        raise ValueError("No reviewed City of Umatilla milestones")
    observations = sorted(milestones.values(), key=lambda row: (row["event_date"], row["key"]), reverse=True)
    packet_hashes(observations)
    return {
        "schema_version": 1, "issuer": ISSUER, "record_kind": "planning", "source_url": INDEX,
        "reviewed_at": reviewed.isoformat(),
        "scope": "Selected City land-use cases from the Umatilla Planning Commission.",
        "reviewed_period": {"start": first.isoformat(), "end": last.isoformat()},
        "next_edition": NEXT_EDITION,
        "source_health": {
            "status": "manual", "case_count": len({row["case_key"] for row in observations}),
            "observation_count": len(observations), "latest_reviewed_meeting_date": last.isoformat(),
            "latest_official_record_date": max(
                (row["confirmed_action_date"] for row in observations if row["confirmed_action_date"]), default=None,
            ),
        },
        "observations": observations,
    }


def write_planning(public_data, snapshot):
    public_data.mkdir(parents=True, exist_ok=True)
    (public_data / f"{STEM}.json").write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with (public_data / f"{STEM}.csv").open("w", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(snapshot["observations"])
    columns = (("case_id", "Case"), ("event_date", "Date"), ("stage", "Planning milestone"),
               ("project_name", "Project"), ("project_type", "Type"), ("site", "Site"), ("summary", "Scope"))
    header = "".join(f"<th>{label}</th>" for _, label in columns)
    rows = []
    for record in snapshot["observations"]:
        cells = "".join(f'<td data-label="{label}">{escape(record[field])}</td>' for field, label in columns)
        links = " · ".join(f'<a href="{escape(record[field])}">{label}</a>' for field, _, label in EVIDENCE if record[field])
        rows.append(f'<tr>{cells}<td data-label="Evidence">{links}</td></tr>')
    period = snapshot["reviewed_period"]
    latest = snapshot["source_health"]["latest_official_record_date"] or "None verified"
    next_edition = snapshot["next_edition"]
    reader = (
        '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>{TITLE}</title>'
        '<style>body{max-width:74rem;margin:1rem auto;padding:0 1rem;font:1rem/1.5 system-ui;color-scheme:light dark}'
        'table{width:100%;border-collapse:collapse;overflow-wrap:anywhere}th,td{text-align:left;padding:.5rem;border-bottom:1px solid GrayText}'
        '@media(max-width:52rem){table,tbody,tr,td{display:block}'
        'thead{position:absolute;clip-path:inset(50%);width:1px;height:1px;overflow:hidden}'
        'td{border:0;padding:.16rem 0}td[data-label]::before{content:attr(data-label) " · ";font-weight:bold}'
        'tr{border-top:1px solid GrayText;padding:.5rem 0}}</style>'
        f'<h1>{TITLE}</h1>'
        f'<p>{escape(snapshot["scope"])} Manually reviewed {escape(snapshot["reviewed_at"][:10])}. '
        f'Coverage {escape(period["start"])} through {escape(period["end"])}. Latest confirmed action {escape(latest)}.</p>'
        f'<p>Next review <a href="{escape(next_edition["official_url"])}">{escape(next_edition["label"])}</a>.</p>'
        f'<p><a href="{STEM}.csv">CSV</a> · <a href="{STEM}.json">JSON and source health</a> · <a href="{INDEX}">City meeting archive</a></p>'
        f'<table><thead><tr>{header}<th>Evidence</th></tr></thead><tbody>{"".join(rows)}</tbody></table></html>\n'
    )
    (public_data / f"{STEM}.csv.html").write_text(reader, encoding="utf-8")

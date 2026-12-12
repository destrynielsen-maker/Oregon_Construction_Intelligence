"""Publish Hermiston planning actions from reviewed public Commission and Council packets."""
import csv
from datetime import date, datetime
from html import escape
import json
from pathlib import Path
import re
from urllib.parse import urlsplit


ISSUER = "Hermiston"
INDEX = "https://www.hermiston.gov/meetings1"
STEM = "hermiston-planning"
INTAKE = Path(__file__).resolve().parents[2] / "data" / "hermiston-planning-intake.json"
DOCKET = "final_replat_docketed"
STAGES = {
    "conditional_use_approved": "Planning Commission approved conditional use",
    "preliminary_replat_approved": "City staff approved preliminary replat",
    DOCKET: "Final replat on Council agenda. Outcome pending.",
}
FIELDS = ("key", "case_key", "record_kind", "issuer", "city", "county", "case_reference", "case_reference_kind",
          "project_name", "stage", "event_date", "confirmed_action_date", "site", "proposed_dwelling_units",
          "proposed_buildings", "proposed_storage_buildings", "summary", "official_evidence_url",
          "official_document_sha256")
COUNT_FIELDS = ("proposed_dwelling_units", "proposed_buildings", "proposed_storage_buildings")


def _official_packet(url):
    packet = urlsplit(url)
    return (
        packet.scheme == "https" and packet.netloc == "mccmeetings.blob.core.usgovcloudapi.net"
        and not packet.query
        and re.fullmatch(r"/hrmstnor-pubu/MEET-Packet-[0-9a-f]{32}\.pdf", packet.path)
        and re.fullmatch(r"page=[1-9][0-9]*", packet.fragment)
    )


def reviewed_snapshot(path=INTAKE):
    intake = json.loads(path.read_text(encoding="utf-8"))
    reviewed = datetime.fromisoformat(intake["reviewed_at"])
    last_meeting = date.fromisoformat(intake["latest_reviewed_meeting_date"])
    next_edition = intake["next_edition"]
    next_date = date.fromisoformat(next_edition["date"])
    if (
        intake["issuer"] != ISSUER or reviewed.tzinfo is None or last_meeting > reviewed.date()
        or next_date <= last_meeting or not _official_packet(next_edition["official_url"])
    ):
        raise ValueError("Dated Hermiston review and official next edition required")

    events = {}
    for entry in intake["observations"]:
        assessor_map = entry["assessor_map"]
        lots = entry["tax_lots"]
        stage = entry["stage"]
        event_date = date.fromisoformat(entry["event_date"])
        if (
            not re.fullmatch(r"[0-9]N[0-9]{4}[A-Z]{1,2}", assessor_map) or not lots
            or any(type(lot) is not int or lot < 1 for lot in lots) or len(lots) != len(set(lots))
            or stage not in STAGES or (stage != DOCKET and event_date > reviewed.date())
            or (event_date > reviewed.date() and event_date != next_date)
            or not _official_packet(entry["official_evidence_url"])
            or not re.fullmatch(r"[0-9a-f]{64}", entry["official_document_sha256"])
            or any(not entry[field].strip() for field in ("project_name", "site", "summary"))
            or any(type(entry[field]) is not int or entry[field] < 0 for field in COUNT_FIELDS)
        ):
            raise ValueError(f"Invalid reviewed Hermiston planning observation for {assessor_map}")
        case_reference = f"{assessor_map} TL {','.join(map(str, sorted(lots)))}"
        case_key = f"OR:HERMISTON:PLANNING:{assessor_map}:{'-'.join(map(str, sorted(lots)))}"
        key = f"{case_key}:{event_date}:{stage}"
        record = {field: entry[field] for field in (*COUNT_FIELDS, "project_name", "event_date", "site", "summary",
                                                    "official_evidence_url", "official_document_sha256")}
        record.update(
            key=key, case_key=case_key, record_kind="planning", issuer=ISSUER, city=ISSUER,
            county="Umatilla County", case_reference=case_reference, case_reference_kind="assessor_map_and_tax_lots",
            stage=STAGES[stage], confirmed_action_date=event_date.isoformat() if stage != DOCKET else None,
        )
        if key in events and events[key] != record:
            raise ValueError(f"Conflicting Hermiston planning milestone {key}")
        events[key] = record

    if not events:
        raise ValueError("No reviewed Hermiston planning observations")
    observations = sorted(events.values(), key=lambda row: (row["event_date"], row["key"]), reverse=True)
    return {
        "schema_version": 1, "issuer": ISSUER, "record_kind": "planning", "source_url": INDEX,
        "reviewed_at": reviewed.isoformat(),
        "scope": "Selected City planning packets for Diamond Run Phase 1, lots 40–46.",
        "next_edition": next_edition,
        "source_health": {
            "status": "manual", "case_count": len({row["case_key"] for row in observations}),
            "observation_count": len(observations), "latest_reviewed_meeting_date": last_meeting.isoformat(),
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
    columns = (("case_reference", "Site reference"), ("event_date", "Date"), ("stage", "Planning milestone"),
               ("project_name", "Project"), ("site", "Site"), ("summary", "Scope"))
    header = "".join(f"<th>{label}</th>" for _, label in columns)
    rows = []
    for event in snapshot["observations"]:
        cells = "".join(f'<td data-label="{label}">{escape(str(event[field]))}</td>' for field, label in columns)
        rows.append(f'<tr>{cells}<td><a href="{escape(event["official_evidence_url"])}">Official evidence</a></td></tr>')
    latest = snapshot["source_health"]["latest_official_record_date"] or "None verified"
    reviewed = snapshot["reviewed_at"][:10]
    next_edition = snapshot["next_edition"]
    reader = (
        '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>Hermiston development planning</title>'
        '<style>body{max-width:74rem;margin:1rem auto;padding:0 1rem;font:1rem/1.5 system-ui;color-scheme:light dark}'
        'table{width:100%;border-collapse:collapse;overflow-wrap:anywhere}th,td{text-align:left;padding:.5rem;border-bottom:1px solid GrayText}'
        '@media(max-width:52rem){table,tbody,tr,td{display:block}'
        'thead{position:absolute;clip-path:inset(50%);width:1px;height:1px;overflow:hidden}'
        'td{border:0;padding:.16rem 0}td[data-label]::before{content:attr(data-label) " · ";font-weight:bold}'
        'tr{border-top:1px solid GrayText;padding:.5rem 0}}</style>'
        '<h1>Hermiston development planning</h1>'
        f'<p>Manually reviewed {escape(reviewed)}. Latest confirmed action {escape(latest)}. {escape(snapshot["scope"])}</p>'
        f'<p>Next review: <a href="{escape(next_edition["official_url"])}">{escape(next_edition["date"])} Council agenda</a>.</p>'
        f'<p><a href="{STEM}.csv">CSV</a> · <a href="{STEM}.json">JSON and source health</a> · '
        f'<a href="{INDEX}">City meetings</a></p>'
        f'<table><thead><tr>{header}<th>Evidence</th></tr></thead><tbody>{"".join(rows)}</tbody></table></html>\n'
    )
    (public_data / f"{STEM}.csv.html").write_text(reader, encoding="utf-8")

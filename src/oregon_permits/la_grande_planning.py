"""Publish a reviewed selection of La Grande's public planning decisions and dockets."""
import csv
from datetime import date, datetime
from html import escape
import json
from pathlib import Path
import re
from urllib.parse import urlsplit


ISSUER = "La Grande"
INDEX = "https://www.cityoflagrande.org/AgendaCenter/City-Council-5/"
STEM = "la-grande-planning"
INTAKE = Path(__file__).resolve().parents[2] / "data" / "la-grande-planning-intake.json"
STAGES = {
    "preliminary_approved": "Preliminary plat approved",
    "accepted_for_signature": "Final plat accepted for signature and recording",
    "final_plat_docketed": "Final plat listed on agenda. Council outcome unverified.",
}
FIELDS = ("key", "case_key", "record_kind", "issuer", "city", "county", "case_id", "project_name", "stage",
          "event_date", "confirmed_action_date", "site", "proposed_lots", "summary", "official_evidence_url",
          "official_document_sha256")


def reviewed_snapshot(path=INTAKE):
    intake = json.loads(path.read_text(encoding="utf-8"))
    review = datetime.fromisoformat(intake["reviewed_at"])
    if review.tzinfo is None or intake["issuer"] != ISSUER:
        raise ValueError("Official La Grande issuer and dated review required")
    events = {}
    for case in intake["observations"]:
        case_id = case["case_id"]
        stage = case["stage"]
        event_date = date.fromisoformat(case["event_date"])
        evidence = urlsplit(case["official_evidence_url"])
        lots = case["proposed_lots"]
        if (
            event_date > review.date() or stage not in STAGES
            or not re.fullmatch(r"(?:489-[0-9]{2}-[0-9]{6}-PLNG|[0-9]{2}-SUB-[0-9]{2})", case_id)
            or evidence.scheme != "https" or evidence.netloc != "www.cityoflagrande.org" or evidence.query
            or not re.fullmatch(r"/AgendaCenter/ViewFile/Agenda/_[0-9]{8}-[0-9]+", evidence.path)
            or not re.fullmatch(r"page=[1-9][0-9]*", evidence.fragment)
            or not re.fullmatch(r"[0-9a-f]{64}", case["official_document_sha256"])
            or type(lots) is not int or lots < 1
            or any(not case[field].strip() for field in ("project_name", "site", "summary"))
        ):
            raise ValueError(f"Invalid reviewed La Grande case {case_id}")
        case_key = f"OR:LA GRANDE:PLANNING:{case_id}"
        key = f"{case_key}:{event_date}:{stage}"
        observation = {
            **case, "key": key, "case_key": case_key, "record_kind": "planning", "issuer": ISSUER,
            "city": "La Grande", "county": "Union County", "stage": STAGES[stage],
            "confirmed_action_date": event_date.isoformat() if stage != "final_plat_docketed" else None,
        }
        if key in events and events[key] != observation:
            raise ValueError(f"Conflicting La Grande milestone {key}")
        events[key] = observation
    if not events:
        raise ValueError("No reviewed La Grande planning observations")
    observations = sorted(events.values(), key=lambda event: (event["event_date"], event["key"]), reverse=True)
    return {
        "schema_version": 1, "issuer": ISSUER, "record_kind": "planning", "source_url": INDEX,
        "reviewed_at": review.isoformat(),
        "scope": "Selected housing subdivision cases from public La Grande City Council packets.",
        "source_health": {
            "status": "manual", "case_count": len({event["case_key"] for event in observations}),
            "observation_count": len(observations), "latest_reviewed_meeting_date": max(event["event_date"] for event in observations),
            "latest_official_record_date": max(
                (event["confirmed_action_date"] for event in observations if event["confirmed_action_date"]), default=None,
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
               ("project_name", "Project"), ("site", "Site"), ("proposed_lots", "Proposed lots"), ("summary", "Scope"))
    headers = "".join(f"<th>{title}</th>" for _, title in columns)
    rows = []
    for event in snapshot["observations"]:
        cells = "".join(f'<td data-label="{label}">{escape(str(event[field]))}</td>' for field, label in columns)
        rows.append(f'<tr>{cells}<td><a href="{escape(event["official_evidence_url"])}">Official evidence</a></td></tr>')
    reviewed = snapshot["reviewed_at"][:10]
    latest = snapshot["source_health"]["latest_official_record_date"] or "None verified"
    reader = (
        '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>La Grande subdivision planning</title>'
        '<style>body{max-width:74rem;margin:1rem auto;padding:0 1rem;font:1rem/1.5 system-ui;color-scheme:light dark}'
        'table{width:100%;border-collapse:collapse;overflow-wrap:anywhere}th,td{text-align:left;padding:.5rem;border-bottom:1px solid GrayText}'
        '@media(max-width:52rem){table,tbody,tr,td{display:block}'
        'thead{position:absolute;clip-path:inset(50%);width:1px;height:1px;overflow:hidden}'
        'td{border:0;padding:.16rem 0}td[data-label]::before{content:attr(data-label) " · ";font-weight:bold}'
        'tr{border-top:1px solid GrayText;padding:.5rem 0}}</style>'
        '<h1>La Grande subdivision planning</h1>'
        f'<p>Manually reviewed {escape(reviewed)}. Latest verified planning decision {escape(latest)}.</p>'
        '<p>Counts describe proposed lots in each plat. The Council can accept a plat for signature and recording.</p>'
        f'<p><a href="{STEM}.csv">CSV</a> · <a href="{STEM}.json">JSON and source health</a> · '
        f'<a href="{INDEX}">City Council packets</a></p>'
        f'<table><thead><tr>{headers}<th>Evidence</th></tr></thead><tbody>{"".join(rows)}</tbody></table></html>\n'
    )
    (public_data / f"{STEM}.csv.html").write_text(reader, encoding="utf-8")

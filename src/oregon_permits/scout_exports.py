"""Static downloads from the same qualified permit rows as the Oregon dashboard."""

import csv
from dataclasses import fields
from html import escape
from io import StringIO
import json
from pathlib import Path

from .models import Permit


STATE_CSV_FIELDS = (
    "state", "jurisdiction", "permit_number", "issued_date", "classification", "permit_type", "building_use",
    "project_name", "address", "contractor", "units", "valuation", "status", "source_name", "source_url",
)
SCOUT_FIELDS = ("key", *(field.name for field in fields(Permit) if field.name != "raw"))
EASTERN_ISSUERS = {
    "Hermiston": "hermiston",
    "Malheur County": "malheur-county",
    "Ontario": "ontario",
    "La Grande": "la-grande",
    "Baker City": "baker-city",
    "Pendleton": "pendleton",
    "Redmond": "redmond",
    "Deschutes County": "deschutes-county",
}
FORMULA_PREFIXES = ("=", "+", "-", "@", "＝", "＋", "－", "＠")


def _cell(value):
    if isinstance(value, (dict, list, bool)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    if isinstance(value, str) and value.lstrip().startswith(FORMULA_PREFIXES):
        return "'" + value
    return value


def _csv_bytes(columns, rows):
    output = StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(columns)
    writer.writerows([_cell(row[field]) for field in columns] for row in rows)
    return output.getvalue().encode("utf-8")


def _csv_view(issuer, filename, csv_bytes, generated_at):
    title = escape(f"{issuer} permits | Oregon")
    # Preserve embedded CR characters through the browser's HTML line-ending normalization.
    csv_text = escape(csv_bytes.decode("utf-8"), quote=False).replace("\r", "&#13;")
    return (
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        f"<title>{title}</title><h1>{title}</h1>"
        f'<p>Generated {escape(generated_at)}. <a href="{escape(filename)}">Download CSV</a></p>'
        f"<pre>{csv_text}</pre></html>\n"
    )


def write_scout_exports(data: Path, public_rows: list[dict], generated_at: str) -> None:
    (data / "permits.csv").write_bytes(_csv_bytes(STATE_CSV_FIELDS, public_rows))
    eastern = {issuer: [] for issuer in EASTERN_ISSUERS}
    for row in public_rows:
        group = eastern.get(row["jurisdiction"])
        if group is not None:
            key = Permit.from_dict(row).key
            group.append(dict(key=key, **{field: row[field] for field in SCOUT_FIELDS[1:]}))

    links = []
    for issuer, slug in EASTERN_ISSUERS.items():
        rows = eastern[issuer]
        stem = f"scout-{slug}"
        json_path = data / f"{stem}.json"
        if not rows and not json_path.is_file():
            continue
        csv_name = f"{stem}.csv"
        payload = {"generated_at": generated_at, "issuer": issuer, "permits": rows}
        json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        content = _csv_bytes(SCOUT_FIELDS, rows)
        (data / csv_name).write_bytes(content)
        (data / f"{csv_name}.html").write_text(
            _csv_view(issuer, csv_name, content, generated_at), encoding="utf-8", newline=""
        )
        links.append(
            f'<li>{escape(issuer)} ({len(rows)}) <a href="{json_path.name}">JSON</a> '
            f'<a href="{csv_name}">CSV</a> <a href="{csv_name}.html">CSV reader</a></li>'
        )

    index = (
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        "<title>Eastern Oregon permit exports for Scout</title>"
        "<h1>Eastern Oregon permit exports for Scout</h1>"
        f"<p>Generated {escape(generated_at)}. Dates follow the dashboard's issued_date field.</p>"
        '<p><a href="sources.json">Source health</a> '
        '<a href="permits.json">State permit JSON</a> <a href="permits.csv">State permit CSV</a></p>'
        "<ul>" + "".join(links) + "</ul></html>\n"
    )
    (data / "scout-index.html").write_text(index, encoding="utf-8")

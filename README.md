# Oregon Construction Intelligence

Sales-oriented public building-permit intelligence for Oregon.

## Current production collectors

- **Portland** — official City of Portland Bureau of Development Services `BDS_Permit` FeatureServer. Production collection uses layer **5 Residential Construction Permit** and layer **2 Commercial Construction Permit**, requesting the newest issued records as JSON.
- **Eugene** — official City of Eugene Planning & Development **Issued Building Permits** report. Production collection requests the public Excel export for a rolling 45-day window and maps issued date, permit number, work type, address, owner, contractor, dwellings, use, valuation and project description.
- **Bend** — official City of Bend nightly open-data permit services. Production collection filters the **Permits and Contractors Table** to issued `BLDG` applications marked `New Construction`, then enriches them from **Permit Applications Poly** with units, building category and census structure. This source provides strong builder/GC, owner, valuation, square-footage, use and address coverage.
- **Hillsboro** — official OpenHillsboro Accela Citizen Access building records plus the City of Hillsboro inspection system. Production collection uses one rolling **21-day** Accela window, keeps only Residential/Commercial Structural Permit records whose authoritative subtype begins `New`, and requires independent City inspection-system validation before a record can qualify as issued new construction. Hillsboro's public systems do not expose a reliable exact issue timestamp, so qualifying Hillsboro records use the date issuance was first observed by this collector and preserve that date on later runs.
- **Gresham** — retained residential, multifamily, and commercial new-construction permits from the City’s Tyler EnerGov source.
- **Beaverton** — official City of Beaverton BEPS / Rhythm CIVICS public building applications. Production automation uses anonymous CIVICS access, queries the native `HouseOrAdu` and `NewCon` work-type streams sorted by authoritative `issuedDateTime`, locally enforces a rolling **45-day** cutoff, and accepts only primary Residential, Multifamily, or Commercial building records. New-house records additionally require the authoritative `SFRdetNew` occupancy so standalone ADUs are not promoted. Public records provide valuation, square footage, project/address detail and, when present, the primary contractor.
- **Salem** — official [City of Salem Structure Permits](https://services.arcgis.com/kIA6yS9KDGqZL7U3/arcgis/rest/services/Structure_Permits/FeatureServer/0). The rolling 45-day search uses the official issue date and reconciles every row in the city's `New` work category. It covers primary dwellings and clearly described primary commercial or multifamily buildings. Individual records link to official city evidence. Contractor, valuation, and unit counts are unavailable from this layer.
- **Medford** — [City of Medford Housing Production](https://maps.medfordmaps.org/arcgis/rest/services/Public/HousingProduction_Service/FeatureServer/1) and [City of Medford TRAKiT](https://maps.medfordmaps.org/arcgis/rest/services/TRAKiTExport/TRAKiTPermits_service/FeatureServer/1). The rolling 45-day collection covers new detached homes, townhomes, and duplexes whose official permit number, issue day, construction subtype, and jobsite agree in both city layers. Source health reports permits still waiting for that cross-check. Individual records link to the city. This scope excludes standalone ADUs, manufactured homes, remodels, and commercial work. Data supplied by the [City of Medford Open Data](https://opendata-medford.hub.arcgis.com/) under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The collector normalizes dates and addresses, selects qualifying permit types, and omits contractor names and valuation from this cross-checked view.
- Collectors validate their expected source/schema and retain permit history between runs.
- Deferred submittals (`DFS`), revisions (`REV`) and identified accessory structures do **not** qualify as standalone new-construction leads.

### Source access holds

Automated collection is paused for Gresham, Ontario, La Grande, Baker City, and Pendleton following HTTP 403 responses. Source health shows the last actual attempts and successful collections. Prior records remain searchable with their original evidence. The four Eastern Oregon issuers require authorized issuance-date exports or another approved source.

## Outputs

- `public/index.html` — sortable/filterable lead dashboard
- `public/data/permits.json` — qualifying new-construction permits
- `public/data/permits.csv` — the statewide qualifying permit IDs, issue dates, project details, reported contractors, valuation and source links
- `public/data/scout-index.html` — eastern issuer JSON, CSV, and browser-readable copies of the CSV using the same permit IDs and `issued_date` values as the dashboard
- `public/data/sources.json` — collector health/freshness
- `public/data/builders.json` — 90-day contractor rollups when contractor data is available
- RSS: all new construction, multifamily, single family, commercial, and top opportunities

CSV text that could be interpreted as a spreadsheet formula is escaped with a leading apostrophe. Source evidence and original date values remain available in the JSON exports.

## Local run

```bash
pip install -r requirements.txt
PYTHONPATH=src python -m unittest discover -s tests -v
PYTHONPATH=src python -m oregon_permits.main
```

## Automation

GitHub Actions runs every six hours and on changes merged to `main`, commits generated permit history/data, then deploys `public/` to GitHub Pages.

See `docs/SOURCE_DIRECTORY.md` for rep-facing Oregon permit and development sources.

## La Grande subdivision planning

The La Grande planning reader publishes selected reviewed subdivision decisions and dockets from [City Council meeting packets](https://www.cityoflagrande.org/AgendaCenter/City-Council-5/). It records when the City approved a preliminary plat, accepted a final plat for signature and recording, or listed a final-plat request. Proposed lots describe the plat.

A reviewer updates `data/la-grande-planning-intake.json` with the official case number, dated stage, exact evidence page and document SHA-256. The scheduled workflow republishes this intake until another review. The issued permit exports and Eastern Oregon source access holds follow their existing paths.


### Hermiston development planning

The separate reviewed Hermiston reader publishes the November 12 conditional-use vote,
November 13 preliminary replat and December 14 Council docket for Diamond Run Phase 1
lots 40–46. The 28 dwellings and five storage buildings are proposed. The Council docket
has no confirmed action date. The official assessor map and seven tax lots identify the site.
The reviewed intake includes the next Council edition and exact public packet evidence.
Ordinary collection republishes these planning exports alongside the independent issued-permit exports.


### City of Umatilla development planning

The separate reviewed intake publishes the July 28 McNary multifamily conditional-use
approval (CU-2-26) and the November 24 Cloud 45 RV park docket (CU-3-26). The records
span selected City Planning Commission cases through November 24. Use the approval date
from the July vote and its subsequent minutes confirmation. A later draft for an unrelated
shop variance repeats the McNary case and has been excluded. Cloud 45 has no confirmed
action date. Review the published November 24 minutes or the next Commission packet.

The [preliminary McNary drawing](https://umatilla.civicweb.net/document/53393#page=26)
shows six townhomes in the current concept and 14 in future buildings. Keep both
figures in planning. The [conditions](https://umatilla.civicweb.net/document/53393#page=24)
call for separate review on adjoining lot 2200. The drawing establishes neither
building issuance nor a construction start. The planning CSV appends the optional
plan link and document hash. The earlier action, scope and minutes links remain.
The site follows Columbia Boulevard on pages 10 and 26. Pages 15 and 16 also
use Columbia Street for the same access. The unit counts come from the four
building rows of A-101. The Commission vote does not certify these counts.

The City's structural authority code 877 and Umatilla County follow their separate source paths.
Regular builds republish this reviewed planning intake with its original review timestamp.

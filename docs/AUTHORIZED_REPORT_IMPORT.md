# Authorized permit report intake

Use the intake to compare a government-issued file against an existing Oregon permit ledger. It returns a review with additions, candidate corrections, rejected rows, and unchanged IDs. The command performs no network requests, writes no permit history, and triggers no scheduled collection or publication.

```powershell
$env:PYTHONPATH = "src"
python -m oregon_permits.authorized_import "C:\private\issued.xlsx" "C:\private\manifest.json" --ledger "data/permits.json" --evidence-dir "C:\private\permit-evidence"
```

The optional evidence directory receives a content-addressed copy of the original file and a separate manifest receipt. Store both there under the agency's access conditions. Keep agency correspondence and any confidential report or receipt outside the repository. Use a public report or department landing URL without credentials, query strings or fragments for the batch evidence link. Keep restricted links and the manifest's authorization conditions in the private receipt. The preview identifies each matched candidate by file hash and report page, worksheet row or CSV ending line.

## Manifest

Set `layout` to `csv`, `xlsx`, or `malheur-monthly-pdf`. Identify the exact authorized file with its lowercase SHA-256. Record `agency`, `geographic_scope`, `period_start`, `period_end`, `delivered_at` with a timezone offset, `delivery_reference`, `access_conditions`, and the approved public `evidence_url`. Set `date_basis` to `original_official_issue` only when verified. If a verified publisher or delivery count is available, set `expected_rows`. Otherwise the preview labels the tally as observed file rows.

For CSV and XLSX, `columns` maps `permit_number`, `issued_date`, `permit_type`, and `address` to the exact report headers. Optional mappings support `building_use`, `work_type`, `description`, `units`, `opened_date`, and an explicitly identified `contractor` field. Set an exact `sheet` for XLSX and `header_row` when the header is below the first row. Preserve identifiers as workbook text including any leading zeroes. Text dates use ISO or the configured full-year month/day/year format. Unmapped fields are excluded, including owner or applicant contact data.

For more than one issuing authority, map a row-level `issuer` column and supply `issuers` as an exact mapping to canonical state-feed issuer labels. A file confirmed to belong to one issuing authority may specify `fixed_issuer` without an issuer column. Shared portal codes, mailing cities, and jobsite addresses provide context for review. Issuer assignment comes from the agency evidence.

For structural and dwelling IDs in the form `NNN-YY-NNNNNN-STR` or `NNN-YY-NNNNNN-DWL`, the CSV and XLSX preview checks Baker City (124), La Grande (489), Ontario (653) and Pendleton (673) against the verified mapping or fixed issuer. Codes 124 and 489 also accept an explicit mapping to Baker County and Union County respectively. A conflicting code or issuer sends the row to review without reassigning it. Other numbering systems require manual verification.

For a report without a status column, set `issued_only` after validating its official scope. Its official issue date remains available and its current status stays unknown. For mixed reports, map `status` and list the exact `issued_statuses`. An application date remains separately identifiable. The November Baker City acceptance control is `124-26-000942-STR`, opened October 8 and issued November 18, 2026. Run that control on an actual authorized BCD report when delivered. [BCD report definitions](https://www.oregon.gov/bcd/epermitting/help/records/pages/psu-survey-reports.aspx)

For a text-backed Malheur County monthly PDF, set `fixed_issuer` to `Malheur County`. Use the exact full report month and leave column mappings unset. The existing issuer 541 parser reconciles its printed totals, report period, structural classification and page evidence. Each other PDF layout requires a validated source adapter, including exact issue-date semantics and missing-page checks.

Review proposed corrections against agency evidence before approving any later release. Identical duplicate rows fold, conflicting IDs stay out of the candidate set, and a row's absence has no effect on the existing ledger. A nonzero exit indicates rejected rows or a blocked file-level check. The preview preserves the report's original issue dates even when the delivery is later.

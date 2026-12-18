(() => {
  const element = id => document.getElementById(id);
  const sourceGeography = {"Portland": ["Portland", null], "Bend": ["Bend", "Deschutes"], "Eugene": ["Eugene", "Lane"], "Medford": ["Medford", "Jackson"], "Hermiston": ["Hermiston", "Umatilla"], "Beaverton": ["Beaverton", "Washington"], "Gresham": ["Gresham", "Multnomah"], "Salem": ["Salem", null], "Redmond": ["Redmond", "Deschutes"], "Ontario": ["Ontario", "Malheur"], "Pendleton": ["Pendleton", "Umatilla"], "Deschutes County": [null, "Deschutes"], "Malheur County": [null, "Malheur"]};
  const postalCity = /,\s*([\p{L}][\p{L}\s.'-]*?),\s*(?:Oregon|OR)(?:[,\s]+\d{5}(?:-\d{4})?)?\s*$/iu;
  function placeCounty(permit) {
    const supplied = permit.county || permit.raw?.county;
    const county = supplied === 'MULT' ? 'Multnomah'
      : supplied || sourceGeography[permit.jurisdiction]?.[1];
    return county && !/\bcounty$/i.test(county) ? county + ' County' : county;
  }
  function placeCity(permit) {
    return permit.city || permit.raw?.site_city || permit.raw?.reported_city ||
      sourceGeography[permit.jurisdiction]?.[0] || postalCity.exec(permit.address || '')?.[1];
  }
  const geography = PermitGeography.mount({
    countyHost: document.getElementById('countyGeography'),
    cityHost: document.getElementById('cityGeography'),
    getCounty: placeCounty,
    getCity: placeCity,
    getState: permit => permit.state || 'OR',
    onChange: render,
  });

  const filterIds = [
    'search', 'classification', 'jurisdiction', 'days', 'dateBasis', 'issuedFrom', 'issuedTo', 'statusFilter',
    'minScore', 'maxScore', 'minUnits', 'minValuation', 'maxValuation'
  ];
  const controls = Object.fromEntries(filterIds.map(id => [id, element(id)]));
  const view = element('dashboardView');
  const isOpportunityView = () => view.value === 'opportunities';
  const sortButtons = [...document.querySelectorAll('th button[data-sort]')];
  const resultTable = document.querySelector('.permit-results');
  const pager = document.querySelector('.permit-pager');
  const mobileSort = element('mobileSort');
  const mobileDirection = element('mobileSortDirection');
  const pageSize = 50;
  const collator = new Intl.Collator('en-US', {numeric: true, sensitivity: 'base'});
  const currency = new Intl.NumberFormat('en-US', {style: 'currency', currency: 'USD'});
  const mountainTime = new Intl.DateTimeFormat('en-US', {
    timeZone: 'America/Denver', month: 'short', day: 'numeric', year: 'numeric',
    hour: 'numeric', minute: '2-digit', timeZoneName: 'short',
  });
  const mountainDate = new Intl.DateTimeFormat('en-US', {
    timeZone: 'America/Denver', year: 'numeric', month: '2-digit', day: '2-digit'
  });
  const state = {
    records: [], byKey: new Map(), health: new Map(), matches: [], page: 0, sort: 'issued',
    direction: 'desc', ready: false
  };
  const classLabels = {
    SINGLE_FAMILY: 'Single-family', MULTIFAMILY: 'Multifamily', COMMERCIAL: 'Commercial',
    RESIDENTIAL: 'Residential (type unspecified)'
  };
  const healthLabels = {
    healthy: 'Healthy', stale: 'Stale', warning: 'Warning', degraded: 'Degraded',
    error: 'Failed', no_data: 'No records returned'
  };
  const csvFields = [
    'state', 'jurisdiction', 'permit_number', 'issued_date', 'classification', 'permit_type',
    'building_use', 'project_name', 'address', 'contractor', 'units', 'valuation', 'status',
    'source_name', 'source_url', 'date_basis', 'observed_issued_date', 'evidence_url', 'score'
  ];

  function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, char => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
    })[char]);
  }

  function safeUrl(value) {
    const safe = PermitUI.safeExternalUrl(value);
    return safe ? new URL(safe) : null;
  }

  function preciseEvidence(url, permit) {
    if (!url || url.protocol !== 'https:' || url.username || url.password || url.port) return '';
    const {hostname, pathname, searchParams, hash} = url;
    const raw = permit.raw || {};
    if (permit.state === 'OR' && permit.jurisdiction === 'Bend' &&
        permit.source_name === 'City of Bend Open Data — Permits and Contractors' &&
        hostname === 'services5.arcgis.com' &&
        pathname === '/JisFYcK2mIVg9ueP/arcgis/rest/services/Permits_and_Contractors_Table/FeatureServer/0' &&
        !url.search && !hash && /^[A-Za-z0-9-]{6,40}$/.test(permit.permit_number) &&
        raw.permit_type_code === 'BLDG' && /^New Construction/.test(raw.work_proposed || '') &&
        Number.isSafeInteger(raw.table_object_id) && raw.table_object_id > 0 &&
        (raw.ApplicationNumber == null || String(raw.ApplicationNumber).trim() === permit.permit_number)) {
      // The accepted collector copies ApplicationNumber into permit_number.
      // OBJECTIDs can be reassigned during source refreshes, so never use them as a permit identity.
      const record = new URL(url.href);
      record.pathname += '/query';
      record.search = new URLSearchParams({
        where: "ApplicationNumber = '" + permit.permit_number + "'",
        outFields: 'ApplicationNumber,StatusDesc,ApplicationType,BuildingUse,ApplicationDate,PermitTypeCode,PermitTypeDescription,PermitIssueDate,SQFT,ProjectValuation,ZoningDesc,Description,Address,Owner,TAXLOT,ContractorName,GeneralContractorName,OBJECTID',
        returnGeometry: 'false', f: 'pjson'
      }).toString();
      return record.href;
    }
    const agencies = {Hillsboro: 'HILLSBORO', Ontario: 'ONTARIO', 'Baker City': 'BAKER_CITY',
      'La Grande': 'LAGRANDE', Pendleton: 'PENDLETON'};
    const specificRecord =
      (permit.jurisdiction === 'Portland' && hostname === 'www.portlandmaps.com' &&
        raw.source_construction_layer === true && [2, 5].includes(raw.source_layer_id) &&
        /^\/detail\/permit\/[1-9]\d*_did\/$/.test(pathname) && !hash && !url.search) ||
      (permit.jurisdiction === 'Eugene' && hostname === 'pdd.eugene-or.gov' &&
        pathname.toLowerCase() === '/buildingpermits/permitreport' && !hash &&
        searchParams.getAll('log').length === 1 && searchParams.get('log') === permit.permit_number) ||
      (agencies[permit.jurisdiction] && ['aca-oregon.accela.com', 'aca-prod.accela.com'].includes(hostname) &&
        pathname.toLowerCase().endsWith('/cap/capdetail.aspx') && !hash &&
        searchParams.get('agencyCode') === agencies[permit.jurisdiction] &&
        ['capID1', 'capID2', 'capID3'].every(key => searchParams.getAll(key).length === 1 && searchParams.get(key))) ||
      (permit.jurisdiction === 'Salem' && hostname === 'services.arcgis.com' &&
        pathname === '/kIA6yS9KDGqZL7U3/arcgis/rest/services/Structure_Permits/FeatureServer/0/query' &&
        !hash && searchParams.getAll('where').length === 1 &&
        /^FOLDERRSN = [1-9]\d*$/.test(searchParams.get('where') || '')) ||
      (permit.jurisdiction === 'Medford' && hostname === 'maps.medfordmaps.org' &&
        pathname === '/arcgis/rest/services/Public/HousingProduction_Service/FeatureServer/1/query' &&
        !hash && searchParams.getAll('where').length === 1 && /^BRNW\d{2}-\d{5}$/.test(permit.permit_number) &&
        searchParams.get('where') === "PERMIT_NO = '" + permit.permit_number + "'") ||
      (permit.jurisdiction === 'Gresham' && hostname === 'greshamor-energovweb.tylerhost.net' &&
        pathname.toLowerCase() === '/apps/selfservice/' && !url.search &&
        /^[a-f0-9-]{36}$/i.test(raw.case_id || '') && hash.toLowerCase() === '#/permit/' + raw.case_id.toLowerCase());
    // Deschutes pagination is a report search, not a permanent link to one permit.
    const specificPage =
      ({Hermiston: 'www.hermiston.gov', 'Malheur County': 'bldgmalheurco.org'}[permit.jurisdiction] === hostname &&
        /\.pdf$/i.test(pathname) && /^#page=[1-9]\d*$/.test(hash) && hash === '#page=' + raw.source_page);
    return specificRecord || specificPage ? url.href : '';
  }

  function classificationLabel(value) {
    return classLabels[value] || (value ? String(value).replaceAll('_', ' ') : 'Type not reported');
  }

  function recordLinks(permit) {
    const evidence = safeUrl(permit.evidence);
    const original = safeUrl(permit.sourceLink);
    const sourceInfo = state.health.get(permit.jurisdiction);
    let source = safeUrl(sourceInfo?.source_url);
    const knownSource = original && (source?.hostname === original.hostname ||
      permit.jurisdiction === 'Laramie County' && original.hostname === 'www.laramiecountywy.gov' &&
      permit.raw?.report_url === permit.source_url);
    let evidenceLabel = 'Open official record';
    let sourceLabel = 'Open source information';
    let linkNote = '';
    if (evidence) {
      if (permit.jurisdiction === 'Bend' && /\/FeatureServer\/0\/query$/.test(evidence.pathname)) evidenceLabel = 'Open official record data';
      else if (/\.xlsx?$/i.test(evidence.pathname)) evidenceLabel = 'Open official workbook';
      else if (/^#page=\d+$/.test(evidence.hash)) evidenceLabel = 'Open official report, page ' + evidence.hash.slice(6);
      else if (evidence.hostname === 'socobd.com') evidenceLabel = 'Open official daily report';
    } else if (permit.jurisdiction === 'Kennewick' && original?.hostname === 'www.go2kennewick.com' &&
        original.pathname.toLowerCase().startsWith('/archivecenter/viewfile/')) {
      source = original;
      sourceLabel = 'Open latest report';
      linkNote = 'This report URL changes weekly and may no longer contain this permit. The collected fields preserve the original report period, page and document hash.';
    } else if (['Deschutes County', 'Redmond'].includes(permit.jurisdiction) && original?.hostname === 'webapps.deschutes.org' && original.pathname === '/CDDPermits/') {
      source = original;
      sourceLabel = 'Open issued report results';
      linkNote = 'These are report results, not a permanent permit page. Find permit ' + permit.permit_number + ' in the report; results can move between pages.';
    } else if (knownSource && /\.pdf$/i.test(original.pathname)) {
      source = original;
      sourceLabel = 'Open official report PDF';
      linkNote = 'The source provides a report without a verified page link for this permit. Find permit ' + permit.permit_number + ' in the document.';
    } else if (knownSource && (/(?:FeatureServer|MapServer)\/\d+\/?$/i.test(original.pathname) ||
        original.hostname === 'www.arcgis.com' && original.pathname === '/home/item.html')) {
      source = original;
      sourceLabel = 'Open source dataset';
      linkNote = 'A verified permit-specific link is not published. Search this official dataset for permit ' + permit.permit_number + '.';
    } else if (knownSource && /\/(?:search\/permit\.aspx|lookup-record)\/?$/i.test(original.pathname) &&
        !original.searchParams.has('ActivityNo')) {
      source = original;
      sourceLabel = 'Search official source';
      linkNote = 'A verified permit-specific link is not published. Search the source for permit ' + permit.permit_number + '.';
    } else if (!evidence) {
      // An unrecognized record URL may identify a different permit. Only use the
      // issuer's source page as navigation; retain the original URL as collected text.
      linkNote = 'A verified official record link is not published. The original source URL is included in the collected fields.';
    }
    return {
      evidenceUrl: evidence?.href || '', evidenceLabel,
      sourceUrl: source?.href || '', sourceLabel, linkNote
    };
  }

  function permitKey(permit) {
    return [permit.state, permit.jurisdiction.trim().toLowerCase(),
      permit.permit_number.trim().toLowerCase()].join('|');
  }

  function preparePermit(permit) {
    const raw = permit.raw || {};
    const dateBasis = !permit.issued_date ? '' : raw.issued_date_basis === 'first_observed_issued'
      ? 'observed' : 'official';
    const sourceUrl = safeUrl(permit.source_url);
    const searchText = [
      permit.address, permit.contractor, permit.owner, permit.project_name, permit.permit_number,
      permit.permit_type, permit.classification, classificationLabel(permit.classification),
      permit.jurisdiction, permit.building_use
    ].join(' ').toLowerCase();
    return {
      ...permit, collectedRecord: permit, key: permitKey(permit), dateBasis, searchText,
      sourceLink: sourceUrl?.href || '', evidence: preciseEvidence(sourceUrl, permit)
    };
  }

  function numberOrNull(value) {
    if (typeof value !== 'number' && (typeof value !== 'string' || !value.trim())) return null;
    const number = Number(value);
    return Number.isFinite(number) ? number : null;
  }

  function dateForDisplay(value) {
    if (!value) return 'Unavailable';
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? 'Unavailable' : mountainTime.format(date);
  }

  function dateWindow() {
    // Either explicit endpoint defines a custom range and replaces the rolling preset.
    if (controls.issuedFrom.value || controls.issuedTo.value) {
      return {from: controls.issuedFrom.value, through: controls.issuedTo.value, custom: true};
    }
    const rollingDays = Number(controls.days.value);
    if (!rollingDays) return {from: '', through: '', custom: false};

    // Count today as day one. Use UTC only for calendar arithmetic across DST changes.
    const {year, month, day} = Object.fromEntries(
      mountainDate.formatToParts(new Date()).map(({type, value}) => [type, value])
    );
    const start = new Date(Date.UTC(Number(year), Number(month) - 1, Number(day) - rollingDays + 1));
    return {
      from: start.toISOString().slice(0, 10), through: [year, month, day].join('-'), custom: false
    };
  }

  function activeFilters() {
    return {
      ...dateWindow(), basis: controls.dateBasis.value, status: controls.statusFilter.value,
      minScore: isOpportunityView() ? Number(controls.minScore.value) : 0,
      maxScore: isOpportunityView() ? numberOrNull(controls.maxScore.value) : null,
      minUnits: numberOrNull(controls.minUnits.value),
      minValuation: numberOrNull(controls.minValuation.value),
      maxValuation: numberOrNull(controls.maxValuation.value),
    };
  }

  function filterSummary({from, through, basis, custom, status, minScore, maxScore, minUnits, minValuation, maxValuation}) {
    const parts = [];
    if (from || through) {
      const period = from && through ? from + ' through ' + through : from ? 'Since ' + from : 'Through ' + through;
      parts.push(custom ? 'Custom dates · ' + period : period + ' (Mountain calendar)');
    }
    if (basis) parts.push(basis === 'official' ? 'Official issue dates' : 'First observed issued dates');
    if (status) parts.push('Source status · ' + status);
    if (minScore) parts.push('Minimum score ' + minScore + '+');
    if (maxScore != null) parts.push('Maximum score ' + maxScore);
    if (minUnits != null) parts.push('At least ' + minUnits + ' units');
    if (minValuation != null) parts.push('Valuation from ' + currency.format(minValuation));
    if (maxValuation != null) parts.push('Valuation through ' + currency.format(maxValuation));
    return parts.join(' · ');
  }

  function sortValue(permit, key) {
    switch (key) {
      case 'score': return numberOrNull(permit.score);
      case 'issued': return permit.issued_date || null;
      case 'type': return [permit.classification, permit.permit_type].join(' ');
      case 'jurisdiction': return permit.jurisdiction;
      case 'project': return [permit.project_name, permit.address].join(' ');
      case 'contractor': return permit.contractor || '';
      case 'units': return numberOrNull(permit.units);
      case 'valuation': return numberOrNull(permit.valuation);
      default: return permit.permit_number;
    }
  }

  function comparePermits(first, second) {
    const a = sortValue(first, state.sort);
    const b = sortValue(second, state.sort);
    if (a == null) return b == null ? 0 : 1;
    if (b == null) return -1;
    const comparison = typeof a === 'number' && typeof b === 'number' ? a - b : collator.compare(a, b);
    return state.direction === 'asc' ? comparison : -comparison;
  }

  function selectedPermits({from, through, basis, status, minScore, maxScore, minUnits, minValuation, maxValuation}) {
    const search = controls.search.value.trim().toLowerCase();
    const classification = controls.classification.value;
    const jurisdiction = controls.jurisdiction.value;
    return state.records.filter(permit => {
      if (!geography.matches(permit)) return false;
      const date = permit.issued_date || '';
      const score = Number(permit.score || 0);
      const units = numberOrNull(permit.units);
      const valuation = numberOrNull(permit.valuation);
      return (!search || permit.searchText.includes(search)) &&
        (!classification || (permit.classification || 'UNKNOWN') === classification) &&
        (!jurisdiction || permit.jurisdiction === jurisdiction) &&
        (!status || permit.status === status) &&
        (!basis || permit.dateBasis === basis) &&
        (!from || date >= from) && (!through || Boolean(date) && date <= through) &&
        (!minScore || score >= minScore) && (maxScore == null || score <= maxScore) &&
        (minUnits == null || units != null && units >= minUnits) &&
        (minValuation == null || valuation != null && valuation >= minValuation) &&
        (maxValuation == null || valuation != null && valuation <= maxValuation);
    }).sort(comparePermits);
  }

  function emptyMessage(from, through) {
    if (from && through && from > through) return 'Choose a through date on or after the effective start date.';
    const jurisdiction = controls.jurisdiction.value;
    const source = state.health.get(jurisdiction);
    if (source?.technical_status === 'error') {
      return 'No retained records match. The last collection failed for ' + jurisdiction + '.';
    }
    if (source?.status === 'no_data') {
      return 'No records match. The latest collection for ' + jurisdiction + ' returned no records.';
    }
    if (source?.status === 'stale') {
      return 'No records match. ' + jurisdiction + ' has stale published coverage.';
    }
    if (jurisdiction && !state.records.some(permit => permit.jurisdiction === jurisdiction)) {
      return 'No automated permit records are published for ' + jurisdiction + '.';
    }
    if (!state.records.length) return 'The published snapshot contains no qualifying permits.';
    return 'No published permits match these filters.';
  }

  function permitRow(permit) {
    const esc = escapeHtml;
    const href = esc(PermitUI.detailHref(permit.key));
    const project = permit.project_name || permit.address || permit.permit_number;
    const otherAddress = permit.address && permit.address !== project ? permit.address : '';
    const dateType = permit.dateBasis === 'observed' ? 'First observed issued'
      : permit.dateBasis === 'official' ? 'Issued' : 'Date unavailable';
    const date = permit.issued_date ? '<br><span>' + esc(permit.issued_date) + '</span>' : '';
    const links = recordLinks(permit);
    const number = links.evidenceUrl ? '<a data-action="official-record" href="' + esc(links.evidenceUrl) +
      '" target="_blank" rel="noopener noreferrer" aria-label="' + esc(permit.permit_number + ' — ' + links.evidenceLabel) +
      '">' + esc(permit.permit_number) + '</a>' : '<span>' + esc(permit.permit_number) + '</span>';
    const officialUrl = links.evidenceUrl || links.sourceUrl;
    const official = officialUrl ? '<br><a data-action="official-source" href="' + esc(officialUrl) +
      '" target="_blank" rel="noopener noreferrer">' + esc(links.evidenceUrl ? links.evidenceLabel : links.sourceLabel) + '</a>'
      : '<br><span class="muted">Official link unavailable</span>';
    const details = '<br><a data-action="view-details" href="' + href + '">View details</a>';
    const status = permit.status ? '<br><span class="muted">' + esc(permit.status) + '</span>' : '';
    const score = isOpportunityView() ? '<td data-label="Score"><strong>' + esc(permit.score ?? '—') + '</strong></td>' : '';
    return `<tr data-permit-key="${esc(permit.key)}">
      <td data-label="Project"><span><a href="${href}"><strong>${esc(project)}</strong></a>${otherAddress
        ? '<br><span class="muted">' + esc(otherAddress) + '</span>' : ''}</span></td>
      <td data-label="Issuing authority"><span>${esc(permit.jurisdiction)}</span></td>
      <td class="record-actions" data-label="Permit"><div>${number}${details}${official}</div></td>
      <td data-label="Milestone"><span>${dateType}${date}${status}</span></td>
      <td data-label="Contractor"><span>${esc(permit.contractor || '—')}</span></td>
      <td data-label="Type"><span><span class="badge">${esc(classificationLabel(permit.classification))}</span>
        <br><span class="muted">${esc(permit.permit_type)}</span></span></td>
      <td data-label="Units"><span>${esc(permit.units ?? '—')}</span></td>
      <td data-label="Valuation"><span>${numberOrNull(permit.valuation) == null ? '—' : currency.format(permit.valuation)}</span></td>
      ${score}
    </tr>`;
  }

  function renderPage() {
    const total = state.matches.length;
    const start = state.page * pageSize;
    const end = Math.min(start + pageSize, total);
    element('rows').innerHTML = state.matches.slice(start, end).map(permitRow).join('');
    element('shownStatus').textContent = total ? 'Showing ' + (start + 1).toLocaleString() + '–' +
      end.toLocaleString() + ' of ' + total.toLocaleString() + ' matching permits · ' + pageSize + ' per page'
      : 'Showing 0 permits';
    resultTable.hidden = !total;
    pager.hidden = total <= pageSize;
    element('previousPage').disabled = state.page === 0;
    element('nextPage').disabled = end >= total;
    element('pageStatus').textContent = total
      ? (start + 1).toLocaleString() + '–' + end.toLocaleString() + ' of ' + total.toLocaleString() : '';
  }

  function renderMatchingSummary(records) {
    const counts = new Map();
    let valuation = 0, correction = 0, reported = 0;
    for (const permit of records) {
      const type = permit.classification || 'UNKNOWN';
      counts.set(type, (counts.get(type) || 0) + 1);
      const amount = numberOrNull(permit.valuation);
      if (amount == null) continue;
      // Preserve the published precision until the final currency display.
      const adjusted = amount - correction;
      const total = valuation + adjusted;
      correction = (total - valuation) - adjusted;
      valuation = total;
      reported++;
    }
    element('matchingTotal').textContent = records.length.toLocaleString('en-US');
    const primary = ['SINGLE_FAMILY', 'MULTIFAMILY', 'COMMERCIAL'];
    for (const [index, id] of ['single', 'multi', 'commercial'].entries()) {
      element(id).textContent = (counts.get(primary[index]) || 0).toLocaleString('en-US');
    }
    const additional = [...counts].filter(([type]) => !primary.includes(type));
    element('additionalTypesCard').hidden = additional.length === 0;
    element('additionalTypes').textContent = additional.reduce((sum, [, count]) => sum + count, 0).toLocaleString('en-US');
    element('additionalTypesBreakdown').textContent = additional
      .map(([type, count]) => classificationLabel(type) + ': ' + count.toLocaleString('en-US')).join(' · ');
    element('valuation').textContent = reported ? currency.format(valuation) : '—';
    element('valuationCoverage').textContent = 'Value reported for ' + reported.toLocaleString('en-US') +
      ' of ' + records.length.toLocaleString('en-US') + ' records';
  }

  function render() {
    if (!state.ready) return;
    const filters = activeFilters();
    const {from, through} = filters;
    state.matches = selectedPermits(filters);
    state.page = 0;
    element('count').textContent = state.matches.length.toLocaleString() + ' matching permits of ' +
      state.records.length.toLocaleString() + ' published';
    renderMatchingSummary(state.matches);
    element('windowStatus').textContent = filterSummary(filters);
    const empty = element('emptyState');
    empty.hidden = state.matches.length !== 0;
    empty.textContent = empty.hidden ? '' : emptyMessage(from, through);
    element('exportCsv').disabled = !state.matches.length;
    const opportunities = isOpportunityView();
    element('permits-heading').textContent = opportunities ? 'Sales opportunities' : 'Building permits';
    element('score-min').hidden = !opportunities;
    element('score-max').hidden = !opportunities;
    element('score-sort-option').hidden = !opportunities;
    element('score-sort-option').disabled = !opportunities;
    for (const button of sortButtons) {
      const active = button.dataset.sort === state.sort;
      if (button.dataset.sort === 'score') button.parentElement.hidden = !opportunities;
      button.querySelector('span').textContent = active ? state.direction === 'asc' ? '▲' : '▼' : '';
      if (active) button.parentElement.setAttribute('aria-sort', state.direction === 'asc' ? 'ascending' : 'descending');
      else button.parentElement.removeAttribute('aria-sort');
    }
    mobileSort.value = state.sort;
    mobileDirection.textContent = state.direction === 'asc' ? 'Ascending' : 'Descending';
    renderPage();
  }

  function setSort(key, toggle = false) {
    if (key === 'score' && !isOpportunityView()) return;
    if (state.sort === key && toggle) state.direction = state.direction === 'asc' ? 'desc' : 'asc';
    if (state.sort !== key) {
      state.sort = key;
      state.direction = ['score', 'issued', 'units', 'valuation'].includes(key) ? 'desc' : 'asc';
    }
    render();
  }

  function permitDetail(key) {
    const permit = state.byKey.get(key);
    if (!permit) return null;
    const raw = permit.raw || {};
    const contractorRole = permit.contractor && permit.contractor === raw.general_contractor_reported
      ? 'General contractor reported by source' : 'Contractor reported by source';
    const sourceInfo = state.health.get(permit.jurisdiction);
    const links = recordLinks(permit);
    return {
      title: permit.project_name || permit.address || 'Permit ' + permit.permit_number,
      issuer: permit.jurisdiction,
      id: permit.permit_number,
      classification: [classificationLabel(permit.classification), permit.permit_type].filter(Boolean).join(' · '),
      milestone: permit.dateBasis === 'observed' ? 'Issuance observed' : 'Issued',
      officialDate: permit.dateBasis === 'official' ? permit.issued_date : null,
      address: permit.address,
      parties: [{name: permit.contractor, role: contractorRole}, {name: permit.owner, role: 'Owner reported by source'}],
      units: permit.units, valuation: permit.valuation, score: permit.score,
      description: raw.description && raw.description !== permit.project_name ? raw.description : '',
      ...links,
      collectedRecord: permit.collectedRecord,
      facts: [
        ['First observed issued', permit.dateBasis === 'observed' ? permit.issued_date : null],
        ['Application date', raw.application_date],
        ['Record opened', raw.official_opened_date],
        ['Source status', permit.status],
        ['Source', permit.source_name],
        ['Coverage note', sourceInfo?.note],
        ['Coverage status', sourceInfo ? healthLabels[sourceInfo.status] || sourceInfo.status : null]
      ]
    };
  }

  function exportCsv() {
    const rows = state.matches.map(permit => {
      const data = {
        ...permit, issued_date: permit.dateBasis === 'official' ? permit.issued_date : '',
        date_basis: permit.dateBasis, observed_issued_date: permit.dateBasis === 'observed' ? permit.issued_date : '',
        evidence_url: permit.evidence
      };
      return csvFields.map(field => data[field]);
    });
    PermitUI.downloadCsv('oregon-construction-matching.csv', csvFields, rows);
  }

  function renderSourceHealth(sources) {
    const available = new Map();
    for (const permit of state.records) {
      if (!available.has(permit.jurisdiction)) available.set(permit.jurisdiction, new Set());
      const label = classificationLabel(permit.classification);
      if (label) available.get(permit.jurisdiction).add(label);
    }
    const healthy = sources.filter(source => source.status === 'healthy').length;
    element('coverage').textContent = healthy + ' healthy / ' + sources.length + ' configured issuers';
    element('sourceCards').innerHTML = sources.map(source => {
      const esc = escapeHtml;
      const name = esc(source.source);
      const types = [...(available.get(source.source) || [])].sort().join(', ') || 'None published';
      const officialSource = safeUrl(source.source_url);
      const status = healthLabels[source.status] ? source.status : 'error';
      const note = source.note ? '<p>' + esc(source.note) + '</p>' : '';
      const retained = source.cached_records == null ? '' : '<p>' + source.cached_records.toLocaleString() +
        (source.cached_records === 1 ? ' retained source record · ' : ' retained source records · ') +
        (source.cached_qualifying_records ?? 0).toLocaleString() + ' qualifying</p>';
      const retainedDates = source.cached_newest_permit_date
        ? '<dt>Earliest retained official issue</dt><dd>' + esc(source.cached_oldest_permit_date) + '</dd>' +
          '<dt>Latest retained official issue</dt><dd>' + esc(source.cached_newest_permit_date) + '</dd>'
        : '';
      return `<article class="health-item">
        <h3>${name} <span class="source-${status}">${esc(healthLabels[source.status] || 'Status unavailable')}</span></h3>
        <p class="muted">Published types: ${esc(types)}</p>
        <p>${source.technical_status === 'error' ? 'Latest collection unavailable' :
          'Latest collection: ' + (source.records_seen ?? 0).toLocaleString() + ' source records · ' +
          (source.qualifying_records ?? 0).toLocaleString() + ' qualifying'}</p>
        <dl class="health-dates">
          <dt>Latest source date</dt><dd>${esc(source.newest_permit_date || 'Unavailable')}</dd>
          ${retainedDates}
          <dt>Last attempt</dt><dd>${esc(dateForDisplay(source.last_attempt_at))}</dd>
          <dt>Last success</dt><dd>${esc(dateForDisplay(source.last_success_at))}</dd>
          <dt>Technical status</dt><dd>${esc(source.technical_status || 'Unavailable')}</dd>
          <dt>Freshness</dt><dd>${esc(source.freshness_status || 'Unavailable')}</dd>
        </dl>
        ${retained}${note}
        ${officialSource ? '<a href="' + esc(officialSource.href) + '" target="_blank" rel="noopener noreferrer">Source information</a>' : ''}
      </article>`;
    }).join('');
  }

  function applyViewDefaults() {
    geography.clear();
    for (const [id, control] of Object.entries(controls)) {
      control.value = id === 'days' || id === 'minScore' ? '0' : '';
    }
    state.sort = isOpportunityView() ? 'score' : 'issued';
    state.direction = 'desc';
    render();
  }

  function resetFilters() {
    view.value = 'building';
    applyViewDefaults();
  }

  async function readJson(path) {
    const response = await fetch(path, {cache: 'no-cache'});
    if (!response.ok) throw new Error(path + ' returned HTTP ' + response.status);
    return response.json();
  }

  function revealLinkedDisclosure() {
    const id = window.location?.hash?.slice(1);
    if (['planning', 'coverage-panel', 'downloads', 'rss', 'source-sites'].includes(id)) element(id).open = true;
  }

  function bindControls() {
    view.addEventListener('change', applyViewDefaults);
    for (const [id, control] of Object.entries(controls)) {
      control.addEventListener(control.type === 'number' || id === 'search' ? 'input' : 'change', render);
    }
    for (const button of sortButtons) button.addEventListener('click', () => setSort(button.dataset.sort, true));
    mobileSort.addEventListener('change', () => setSort(mobileSort.value));
    mobileDirection.addEventListener('click', () => setSort(state.sort, true));
    element('previousPage').addEventListener('click', () => { state.page -= 1; renderPage(); });
    element('nextPage').addEventListener('click', () => { state.page += 1; renderPage(); });
    element('reset').addEventListener('click', resetFilters);
    element('exportCsv').addEventListener('click', exportCsv);
    window.addEventListener?.('hashchange', revealLinkedDisclosure);
    revealLinkedDisclosure();
  }

  async function boot() {
    bindControls();
    const [permits, health] = await Promise.allSettled([readJson('data/permits.json'), readJson('data/sources.json')]);
    if (permits.status === 'fulfilled' && Array.isArray(permits.value.permits)) {
      state.records = permits.value.permits.map(preparePermit);
      geography.setRecords(state.records);
      state.byKey = new Map(state.records.map(permit => [permit.key, permit]));
      element('total').textContent = state.records.length.toLocaleString();
      const extraTypes = [...new Set(state.records.map(permit => permit.classification || 'UNKNOWN'))]
        .filter(type => !['SINGLE_FAMILY', 'MULTIFAMILY', 'COMMERCIAL'].includes(type));
      for (const type of extraTypes) controls.classification.add(new Option(classificationLabel(type), type));
      const statuses = [...new Set(state.records.map(permit => permit.status).filter(Boolean))].sort(collator.compare);
      for (const status of statuses) controls.statusFilter.add(new Option(status, status));
      const snapshot = permits.value.generated_at;
      const published = dateForDisplay(snapshot);
      element('updated').textContent = published;
      if (published !== 'Unavailable') element('updated').setAttribute('datetime', snapshot);
      state.ready = true;
    } else {
      element('updated').textContent = 'Unavailable';
      element('count').textContent = 'Permit data unavailable';
      element('emptyState').textContent = 'The published permit file could not be loaded. Source health and feed links remain available.';
      element('emptyState').hidden = false;
    }
    if (health.status === 'fulfilled' && Array.isArray(health.value.sources)) {
      state.health = new Map(health.value.sources.map(source => [source.source, source]));
      renderSourceHealth(health.value.sources);
    } else {
      element('coverage').textContent = 'Source health unavailable';
    }
    const jurisdictions = [...new Set([
      ...state.records.map(permit => permit.jurisdiction), ...state.health.keys()
    ])].sort((a, b) => collator.compare(a, b));
    for (const jurisdiction of jurisdictions) controls.jurisdiction.add(new Option(jurisdiction, jurisdiction));
    render();
    PermitUI.installDetails(permitDetail);
  }

  boot();
})();

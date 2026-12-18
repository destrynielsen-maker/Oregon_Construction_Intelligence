const assert = require('node:assert/strict');
const {test} = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const root = path.resolve(__dirname, '..');
const publicDir = path.join(root, 'public');
const appFile = fs.existsSync(path.join(publicDir, 'assets/oregon-dashboard.js'))
  ? 'oregon-dashboard.js' : 'issued-dashboard-v1.js';
const published = JSON.parse(fs.readFileSync(path.join(publicDir, 'data/permits.json'), 'utf8'));
const sources = JSON.parse(fs.readFileSync(path.join(publicDir, 'data/sources.json'), 'utf8'));
const stateCode = published.permits[0].state;

class Node {
  constructor() {
    this.value = ''; this.textContent = ''; this.innerHTML = ''; this.options = [];
    this.hidden = false; this.disabled = false; this.type = ''; this.listeners = new Map();
  }
  addEventListener(type, listener) { this.listeners.set(type, listener); }
  add(option) { this.options.push(option); }
  setAttribute(name, value) { this[name] = value; }
  removeAttribute(name) { delete this[name]; }
  querySelector() { return this.span ||= new Node(); }
  fire(type = 'change') { this.listeners.get(type)?.({target: this}); }
}

async function dashboard(permits, {hash = '', now = '2026-12-12T12:00:00Z'} = {}) {
  const html = fs.readFileSync(path.join(publicDir, 'index.html'), 'utf8');
  const ids = new Map([...html.matchAll(/\bid="([^"]+)"/g)].map(match => [match[1], new Node()]));
  for (const match of html.matchAll(/<select\b[^>]*id="([^"]+)"[^>]*>([\s\S]*?)<\/select>/g)) {
    const node = ids.get(match[1]);
    for (const option of match[2].matchAll(/<option value="([^"]*)"([^>]*)>([^<]*)<\/option>/g)) {
      node.add({value: option[1], text: option[3]});
      if (node.options.length === 1 || /selected/.test(option[2])) node.value = option[1];
    }
  }
  for (const input of html.matchAll(/<input\b[^>]*id="([^"]+)"[^>]*type="([^"]+)"[^>]*>/g)) ids.get(input[1]).type = input[2];
  const sortButtons = [...html.matchAll(/<button[^>]*data-sort="([^"]+)"[^>]*>/g)].map(match => {
    const button = new Node(); button.dataset = {sort: match[1]}; button.parentElement = new Node(); return button;
  });
  const results = new Node(), pager = new Node();
  let resolver, csv;
  const geo = {setRecords() {}, matches: () => true, clear() {}};
  const NativeDate = Date;
  class FixedDate extends NativeDate {
    constructor(...args) { super(...(args.length ? args : [now])); }
    static now() { return NativeDate.parse(now); }
  }
  const context = {
    URL, URLSearchParams, Intl, Map, Set, Date: FixedDate,
    location: {hash},
    document: {
      getElementById(id) { assert.ok(ids.has(id), 'missing DOM control ' + id); return ids.get(id); },
      querySelectorAll() { return sortButtons; },
      querySelector(selector) { return selector === '.permit-results' ? results : pager; }
    },
    Option: function(text, value) { this.text = text; this.value = value; },
    PermitGeography: {mount: () => geo},
    fetch: async target => ({ok: true, json: async () => target.includes('permits.json')
      ? {generated_at: '2026-12-12T12:00:00Z', permits} : sources})
  };
  context.window = context;
  vm.createContext(context);
  const run = filename => vm.runInContext(fs.readFileSync(path.join(publicDir, 'assets', filename), 'utf8'), context, {filename});
  run('permit-ui-v1.js');
  context.PermitUI = {...context.PermitUI,
    installDetails(fn) { resolver = fn; },
    downloadCsv(filename, headers, rows) { csv = {filename, headers, rows}; }
  };
  if (appFile !== 'oregon-dashboard.js') run('dashboard-state.js');
  run(appFile);
  await new Promise(setImmediate);
  assert.equal(typeof resolver, 'function', 'dashboard finished initialization');
  return {get: id => ids.get(id), detail: key => resolver(key), csv: () => csv,
    click: id => ids.get(id).fire('click'),
    change(id, value) { ids.get(id).value = value; ids.get(id).fire(); },
    input(id, value) { ids.get(id).value = value; ids.get(id).fire('input'); }};
}

const fixture = (number, extra = {}) => ({state: stateCode, jurisdiction: 'Fixture City',
  permit_number: number, issued_date: '2026-12-01', classification: 'SINGLE_FAMILY', score: 50,
  address: 'Fixture jobsite', project_name: 'Fixture project', source_url: '', source_name: 'Fixture source',
  permit_type: 'New building', raw: {nested: {zero: 0, flag: false, missing: null}}, ...extra});
const rowCount = app => (app.get('rows').innerHTML.match(/<tr data-permit-key=/g) || []).length;
const key = p => [p.state, p.jurisdiction.trim().toLowerCase(),
  (p.jurisdiction === 'Boulder' ? p.raw.official_permit_id : p.permit_number).trim().toLowerCase()].join('|');
const many = () => [...Array.from({length: 121}, (_, i) => fixture('FIX-' + i)),
  fixture('FIX-OLD', {issued_date: '2026-10-01'}),
  fixture('FIX-LOW', {score: 5, classification: 'RESIDENTIAL'})];

test('building permits open unfiltered and matching totals and CSV stay fixed across pages', async () => {
  const app = await dashboard(many());
  assert.equal(app.get('dashboardView').value, 'building');
  assert.equal(app.get('total').textContent, '123');
  assert.equal(app.get('matchingTotal').textContent, '123');
  assert.equal(app.get('count').textContent, '123 matching permits of 123 published');
  assert.equal(rowCount(app), 50);
  assert.match(app.get('shownStatus').textContent, /Showing 1–50 of 123/);
  assert.equal(app.get('valuationCoverage').textContent, 'Value reported for 0 of 123 records');
  assert.equal(app.get('valuation').textContent, '—');
  app.click('nextPage');
  assert.equal(rowCount(app), 50);
  assert.match(app.get('shownStatus').textContent, /Showing 51–100 of 123/);
  assert.equal(app.get('matchingTotal').textContent, '123');
  app.click('nextPage');
  assert.equal(rowCount(app), 23);
  app.click('exportCsv');
  assert.equal(app.csv().rows.length, 123);
  const numberColumn = app.csv().headers.indexOf('permit_number');
  assert.equal(new Set(app.csv().rows.map(row => row[numberColumn])).size, 123);
  assert.equal(app.get('days').value, '0');
  assert.equal(app.get('minScore').value, '0');
  assert.equal(app.get('score-min').hidden, true);
  assert.ok(!app.get('rows').innerHTML.includes('data-label="Score"'));
  assert.equal(app.get('additionalTypesCard').hidden, false);
  assert.equal(app.get('additionalTypes').textContent, '1');
  assert.match(app.get('additionalTypesBreakdown').textContent, /Residential \(type unspecified\): 1/);
  assert.ok(app.get('classification').options.some(option => option.value === 'RESIDENTIAL'));
  app.change('classification', 'RESIDENTIAL');
  assert.equal(app.get('count').textContent, '1 matching permits of 123 published');
  assert.equal(app.get('matchingTotal').textContent, '1');
  assert.equal(app.get('single').textContent, '0');
  assert.match(app.get('rows').innerHTML, /FIX-LOW/);
});

test('rolling ranges include exactly N Mountain dates in the table and complete CSV', async () => {
  for (const [days, now, first, last] of [
    [7, '2026-12-17T19:00:00Z', '2026-12-11', '2026-12-17'],
    [30, '2026-12-18T06:59:59Z', '2026-11-18', '2026-12-17'],
    [90, '2026-12-17T19:00:00Z', '2026-09-19', '2026-12-17'],
    [7, '2026-12-18T07:00:00Z', '2026-12-12', '2026-12-18'],
    [7, '2026-03-09T05:59:59Z', '2026-03-02', '2026-03-08'],
    [7, '2026-11-02T06:59:59Z', '2026-10-26', '2026-11-01'],
    [365, '2024-03-01T00:15:00Z', '2023-03-02', '2024-02-29']
  ]) {
    const adjacent = (iso, delta) => new Date(Date.parse(iso) + delta * 86400000).toISOString().slice(0, 10);
    const app = await dashboard([
      fixture('OLD', {issued_date: adjacent(first, -1)}),
      fixture('FIRST', {issued_date: first}),
      fixture('LAST', {issued_date: last, raw: {issued_date_basis: 'first_observed_issued'}}),
      fixture('FUTURE', {issued_date: adjacent(last, 1)}),
      fixture('MISSING', {issued_date: null})
    ], {now});
    app.change('days', String(days));
    assert.equal(app.get('matchingTotal').textContent, '2', now);
    assert.equal(rowCount(app), 2);
    assert.ok(app.get('windowStatus').textContent.includes(first + ' through ' + last + ' (Mountain calendar)'));
    app.click('exportCsv');
    const column = app.csv().headers.indexOf('permit_number');
    assert.deepEqual(Array.from(app.csv().rows, row => row[column]), ['LAST', 'FIRST']);
    app.change('dateBasis', 'official');
    assert.equal(rowCount(app), 1);
    assert.match(app.get('rows').innerHTML, /FIRST/);
    app.change('dateBasis', 'observed');
    assert.equal(rowCount(app), 1);
    assert.match(app.get('rows').innerHTML, /LAST/);
    app.click('reset');
    assert.equal(rowCount(app), 5);
  }
});

test('custom From or Through dates replace the rolling preset and reset restores defaults', async () => {
  const app = await dashboard(many());
  app.change('days', '30');
  app.change('issuedFrom', '2026-09-01');
  app.change('issuedTo', '2026-10-31');
  assert.equal(app.get('days').value, '30');
  assert.equal(app.get('count').textContent, '1 matching permits of 123 published');
  assert.match(app.get('rows').innerHTML, /FIX-OLD/);
  assert.match(app.get('windowStatus').textContent, /^Custom dates ·/);
  app.change('issuedFrom', '');
  assert.equal(app.get('count').textContent, '1 matching permits of 123 published');
  app.change('issuedFrom', '2026-12-12');
  assert.equal(rowCount(app), 0);
  assert.match(app.get('emptyState').textContent, /through date on or after/);
  app.click('reset');
  assert.equal(app.get('issuedFrom').value, '');
  assert.equal(app.get('issuedTo').value, '');
  assert.equal(app.get('minScore').value, '0');
  assert.equal(app.get('days').value, '0');
  assert.equal(app.get('count').textContent, '123 matching permits of 123 published');
});

test('sales view enters with neutral filters and shows active score constraints until reset', async () => {
  const app = await dashboard(many());
  app.change('minScore', '30');
  assert.equal(app.get('matchingTotal').textContent, '123');
  app.change('dashboardView', 'opportunities');
  assert.equal(app.get('permits-heading').textContent, 'Sales opportunities');
  assert.equal(app.get('minScore').value, '0');
  assert.equal(app.get('days').value, '0');
  assert.equal(app.get('matchingTotal').textContent, '123');
  assert.equal(app.get('score-max').hidden, false);
  assert.match(app.get('rows').innerHTML, /data-label="Score"/);
  app.change('minScore', '30');
  app.input('maxScore', '55');
  app.change('days', '30');
  assert.equal(app.get('matchingTotal').textContent, '121');
  assert.match(app.get('windowStatus').textContent, /Minimum score 30\+.*Maximum score 55/);
  app.click('reset');
  assert.equal(app.get('dashboardView').value, 'building');
  assert.equal(app.get('matchingTotal').textContent, '123');
  assert.equal(app.get('minScore').value, '0');
  assert.equal(app.get('maxScore').value, '');
  assert.equal(app.get('windowStatus').textContent, '');
  assert.equal(app.get('score-max').hidden, true);
});

test('matching valuation carries source precision and counts explicitly supplied amounts', async () => {
  const app = await dashboard([
    fixture('MATCH-A', {valuation: 100.0049, units: 2, status: 'Permit Issued'}),
    fixture('MATCH-B', {valuation: 100.0049, units: 2, status: 'Permit Issued', classification: 'COMMERCIAL'}),
    fixture('MATCH-ZERO', {valuation: 0, units: 1, status: 'Closed'}),
    fixture('MATCH-UNKNOWN', {valuation: null, units: 3, status: 'Closed'}),
  ]);
  assert.equal(app.get('valuation').textContent, '$200.01');
  assert.equal(app.get('valuationCoverage').textContent, 'Value reported for 3 of 4 records');
  app.change('statusFilter', 'Permit Issued');
  app.input('minUnits', '2');
  app.input('minValuation', '100');
  app.input('maxValuation', '101');
  assert.equal(app.get('matchingTotal').textContent, '2');
  assert.equal(app.get('single').textContent, '1');
  assert.equal(app.get('commercial').textContent, '1');
  assert.equal(app.get('valuation').textContent, '$200.01');
  assert.equal(app.get('valuationCoverage').textContent, 'Value reported for 2 of 2 records');
  app.click('exportCsv');
  const value = app.csv().headers.indexOf('valuation');
  assert.deepEqual(Array.from(app.csv().rows, row => row[value]), [100.0049, 100.0049]);
  app.input('maxValuation', '100');
  assert.equal(app.get('matchingTotal').textContent, '0');
  assert.equal(app.get('valuation').textContent, '—');
  assert.equal(app.get('exportCsv').disabled, true);
  assert.equal(app.get('updated').datetime, '2026-12-12T12:00:00Z');
  assert.match(app.get('updated').textContent, /Dec 12, 2026.*5:00 AM MST/);
});

test('reviewed planning links stay in the main controls and secondary panels begin closed', async () => {
  const html = fs.readFileSync(path.join(publicDir, 'index.html'), 'utf8');
  const resultsAt = html.indexOf('class="panel results-panel"');
  for (const name of ['la-grande', 'hermiston', 'umatilla-city']) {
    const linkAt = html.indexOf('href="data/' + name + '-planning.csv.html"');
    assert.ok(linkAt > 0 && linkAt < resultsAt);
  }
  for (const id of ['coverage-panel', 'downloads', 'rss', 'source-sites']) {
    const match = html.match(new RegExp('<details[^>]*id="' + id + '"[^>]*>'));
    assert.ok(match && match.index > resultsAt && !/\bopen\b/.test(match[0]), id);
  }
  const app = await dashboard(many(), {hash: '#coverage-panel'});
  assert.equal(app.get('coverage-panel').open, true);
});

test('local detail identity distinguishes issuers and includes exactly the complete published record', async () => {
  const first = fixture('SAME-ID', {project_name: '<script>alert(1)</script>'});
  const second = fixture('SAME-ID', {jurisdiction: 'Other City', raw: {different: true}});
  const app = await dashboard([first, second]);
  assert.equal(app.detail(key(first)).collectedRecord, first);
  assert.equal(app.detail(key(second)).collectedRecord, second);
  assert.notEqual(key(first), key(second));
  assert.equal(app.detail('missing'), null);
  assert.ok(!app.get('rows').innerHTML.includes('<script>'));
  assert.match(app.get('rows').innerHTML, /data-action="view-details"/);
  assert.match(app.get('rows').innerHTML, /View details/);
});

test('permit number opens the matching official record and rejects a different permit at the same host', async () => {
  const issuer = {WA: 'Seattle', OR: 'Eugene', WY: 'Cody', CO: 'Westminster'}[stateCode];
  const native = published.permits.find(p => p.jurisdiction === issuer);
  assert.ok(native, 'official record fixture exists');
  const exact = {...native, issued_date: '2026-12-01', score: 50};
  const wrong = {...exact, permit_number: exact.permit_number + '-WRONG'};
  const app = await dashboard([exact, wrong]);
  assert.equal(app.detail(key(exact)).evidenceUrl, new URL(exact.source_url).href);
  assert.equal(app.detail(key(wrong)).evidenceUrl, '');
  assert.equal((app.get('rows').innerHTML.match(/data-action="official-record"/g) || []).length, 1);
  assert.equal((app.get('rows').innerHTML.match(/data-action="view-details"/g) || []).length, 2);
  const unrelated = {...exact, source_url: 'https://unrelated.invalid/report.pdf'};
  const untrusted = await dashboard([unrelated]);
  assert.equal(untrusted.detail(key(unrelated)).evidenceUrl, '');
  assert.notEqual(untrusted.detail(key(unrelated)).sourceUrl, unrelated.source_url);
  if (stateCode === 'OR') {
    // Portland's service OBJECTID and the publisher's native document ID are
    // different identifiers. Preserve the supplied native link, never synthesize it.
    const historical = published.permits.find(p => p.jurisdiction === 'Portland' &&
      new URL(p.source_url).pathname !== '/detail/permit/' + p.raw.object_id + '_did/');
    assert.ok(historical);
    const retained = await dashboard([historical]);
    assert.equal(retained.detail(key(historical)).evidenceUrl, historical.source_url);
  }
});

test('rolling reports and search results keep accurate fallback labels', async () => {
  const issuer = {WA: 'Kennewick', OR: 'Deschutes County', WY: 'Laramie County', CO: 'Aurora'}[stateCode];
  const native = published.permits.find(p => p.jurisdiction === issuer &&
    (stateCode !== 'WY' || /\.pdf$/i.test(new URL(p.source_url).pathname)));
  assert.ok(native, 'source fallback fixture exists');
  const original = {...native, issued_date: '2026-12-01', score: 50};
  const app = await dashboard([original]);
  const detail = app.detail(key(original));
  assert.equal(detail.evidenceUrl, '');
  assert.equal(detail.sourceLabel, {WA: 'Open latest report', OR: 'Open issued report results',
    WY: 'Open official report PDF', CO: 'Open source dataset'}[stateCode]);
  assert.ok(detail.linkNote);
  assert.ok(!app.get('rows').innerHTML.includes('data-action="official-record"'));
  assert.equal(detail.collectedRecord, original);
});


test('known source layers open exact official record data for every retained source permit', async () => {
  const issuer = stateCode === 'CO' ? 'Aurora' : 'Bend';
  const field = stateCode === 'CO' ? 'Permit_' : 'ApplicationNumber';
  const records = published.permits.filter(p => p.jurisdiction === issuer);
  assert.ok(records.length);
  const app = await dashboard(records);
  assert.equal((app.get('rows').innerHTML.match(/data-action="official-record"/g) || []).length, Math.min(50, records.length));
  for (const record of records) {
    const detail = app.detail(key(record));
    const target = new URL(detail.evidenceUrl);
    assert.equal(target.origin, new URL(record.source_url).origin);
    assert.equal(target.pathname, new URL(record.source_url).pathname + '/query');
    assert.equal(target.searchParams.get('where'), field + " = '" + record.permit_number + "'");
    assert.equal(target.searchParams.getAll('where').length, 1);
    assert.equal(target.searchParams.get('returnGeometry'), 'false');
    assert.equal(target.searchParams.get('f'), 'pjson');
    assert.equal(detail.evidenceLabel, 'Open official record data');
    assert.equal(detail.collectedRecord, record);
  }
  app.click('exportCsv');
  assert.equal(app.csv().rows.length, records.length);
  const numberIndex = app.csv().headers.indexOf('permit_number');
  const linkIndex = app.csv().headers.indexOf('evidence_url');
  for (const row of app.csv().rows) assert.equal(new URL(row[linkIndex]).searchParams.get('where'), field + " = '" + row[numberIndex] + "'");
});

test('source layer record links reject foreign scope, changed identities and existing queries', async () => {
  const issuer = stateCode === 'CO' ? 'Aurora' : 'Bend';
  const original = published.permits.find(p => p.jurisdiction === issuer);
  const variants = [
    {...original, state: 'XX'},
    {...original, jurisdiction: 'Other issuer'},
    {...original, source_name: 'Other source'},
    {...original, source_url: original.source_url.replace(new URL(original.source_url).hostname, 'unrelated.invalid')},
    {...original, source_url: original.source_url.replace(/\d+$/, '999')},
    {...original, source_url: original.source_url + '?where=1%3D1'},
    {...original, source_url: original.source_url + '#unverified'},
    {...original, permit_number: "' OR 1=1"},
    {...original, raw: {}},
    {...original, raw: {...original.raw, [stateCode === 'CO' ? 'Permit_' : 'ApplicationNumber']: 'WRONG-ID'}},
  ];
  for (const record of variants) {
    const app = await dashboard([record]);
    assert.equal(app.detail(key(record)).evidenceUrl, '');
  }
  if (stateCode === 'OR') {
    const reused = {...original, permit_number: 'PRNC209999999'};
    const app = await dashboard([original, reused]);
    const first = new URL(app.detail(key(original)).evidenceUrl);
    const second = new URL(app.detail(key(reused)).evidenceUrl);
    assert.notEqual(first.href, second.href);
    assert.ok(!first.searchParams.get('where').includes('OBJECTID'));
    assert.equal(second.searchParams.get('where'), "ApplicationNumber = 'PRNC209999999'");
  }
});

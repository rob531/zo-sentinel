// Runs app/static/app.html's own <script> under node with a stub DOM and a hand-driven fetch,
// so a test can resolve API responses in any order relative to SPA navigation (r11-330).
// usage: node spa_nav_harness.js <app.html> <scenario>  -> JSON on stdout
'use strict';
const fs = require('fs');
const vm = require('vm');
const [, , htmlPath, scenario] = process.argv;
const html = fs.readFileSync(htmlPath, 'utf8');
const src = html.slice(html.lastIndexOf('<script>') + 8, html.lastIndexOf('</script>'));

const els = {};
function el(id) {
  return els[id] || (els[id] = { id, innerHTML: '', textContent: '', disabled: false, style: {}, value: '',
    addEventListener() {}, classList: { toggle() {} } });
}
// An element exists only while the current #view markup names it (or it is page chrome).
const CHROME = new Set(['view', 'pageTitle', 'who', 'navadmin', 'navMore', 'ubtn']);
const document = {
  getElementById(id) {
    if (CHROME.has(id)) return el(id);
    return el('view').innerHTML.includes(`id="${id}"`) ? el(id) : null;
  },
  querySelectorAll() { return []; },
  querySelector() { return null; },
  createElement() { return { setAttribute() {}, addEventListener() {}, click() {} }; },
  head: { appendChild() {} },
};
const calls = [];
function fetch(url) {
  return new Promise((resolve, reject) => calls.push({ url, resolve, reject, done: false }));
}
function respond(prefix, body, status = 200, last = false) {
  const open = calls.filter(x => !x.done && x.url.startsWith(prefix));
  const c = last ? open[open.length - 1] : open[0];
  if (!c) throw new Error('no pending fetch for ' + prefix + ' in ' + JSON.stringify(calls.map(x => x.url)));
  c.done = true;
  const text = JSON.stringify(body);
  c.resolve({ status, ok: status >= 200 && status < 300, text: async () => text, json: async () => body });
}
function fail(prefix, msg) {
  const c = calls.find(x => !x.done && x.url.startsWith(prefix));
  if (!c) throw new Error('no pending fetch for ' + prefix);
  c.done = true;
  c.reject(new Error(msg));
}
const unhandled = [];
process.on('unhandledRejection', e => unhandled.push(String(e && e.message || e)));
const location = { pathname: '/app', search: '', href: '' };
const ctx = {
  document, fetch, location, console, setTimeout, clearTimeout, AbortController, URLSearchParams,
  encodeURIComponent, alert() {}, atob: s => Buffer.from(s, 'base64').toString('binary'),
  history: { pushState(_s, _t, p) { const [a, b] = p.split('?'); location.pathname = a; location.search = b ? '?' + b : ''; }, back() {} },
  window: { addEventListener() {}, Clerk: null }, URL: { createObjectURL() { return ''; } },
};
vm.createContext(ctx);
const tick = () => new Promise(r => setImmediate(r));
async function settle() { for (let i = 0; i < 20; i++) await tick(); }

const SUMMARY = { risk_distribution: { CRITICAL: 3, HIGH: 5, MEDIUM: 9, LOW: 2 }, unassessed: 1, registry_total: 20,
  scored: 19, by_source: [{ source: 'smithery', count: 19 }] };
const TOP = { servers: [{ server_id: 'stale-dash-row', name: 'STALE_DASHBOARD_ROW', overall_risk: 'CRITICAL' }] };
const ME = { unlimited: true, role: 'user' };
const VERDICT = { server_id: 'srv1', name: 'STALE_VERDICT_NAME', status: 'unassessed', axes: {} };

const scenarios = {
  // Dashboard's 2nd await (/api/top) lands after the user already moved to Reports.
  async dashboard_top_after_reports() {
    vm.runInContext(src, ctx); await settle();             // boot -> viewDashboard
    respond('/api/me', ME); respond('/api/dashboard/summary', SUMMARY); await settle();
    ctx.go('/app/reports'); await settle();
    respond('/api/dashboard/summary', SUMMARY); await settle();
    respond('/api/top', TOP); await settle();
  },
  // Same race, but the stale request fails: its catch must not paint an error over Reports.
  async dashboard_error_after_reports() {
    vm.runInContext(src, ctx); await settle();
    respond('/api/me', ME); respond('/api/dashboard/summary', SUMMARY); await settle();
    ctx.go('/app/reports'); await settle();
    respond('/api/dashboard/summary', SUMMARY); await settle();
    fail('/api/top', 'STALE_DASH_ERROR'); await settle();
  },
  // A slow verdict lands after the user left the detail page for Submit.
  async detail_after_submit() {
    location.pathname = '/app/server/srv1';
    vm.runInContext(src, ctx); await settle();
    respond('/api/me', ME); await settle();
    ctx.go('/app/submit'); await settle();
    respond('/api/verdict/', VERDICT); await settle();
  },
  // An Explore search lands after the user left Explore (its #results is gone).
  async explore_after_submit() {
    location.pathname = '/app/explore';
    vm.runInContext(src, ctx); await settle();
    respond('/api/me', ME); await settle();
    ctx.go('/app/submit'); await settle();
    respond('/api/servers', { servers: [{ server_id: 'x', name: 'STALE_SEARCH_ROW' }], next_after: null }); await settle();
  },
  // Controls: no navigation, every response in order -> the page renders as before.
  async dashboard_alone() {
    vm.runInContext(src, ctx); await settle();
    respond('/api/me', ME); respond('/api/dashboard/summary', SUMMARY); await settle();
    respond('/api/top', TOP); await settle();
  },
  async reports_alone() {
    location.pathname = '/app/reports';
    vm.runInContext(src, ctx); await settle();
    respond('/api/me', ME); respond('/api/dashboard/summary', SUMMARY); await settle();
  },
  async explore_alone() {
    location.pathname = '/app/explore';
    vm.runInContext(src, ctx); await settle();
    respond('/api/me', ME); await settle();
    respond('/api/servers', { servers: [{ server_id: 'x', name: 'FRESH_SEARCH_ROW' }], next_after: null }); await settle();
    respond('/api/me', ME); await settle();
  },
  // Back to the same route while the first load is in flight: only the newer load may paint.
  async dashboard_twice() {
    vm.runInContext(src, ctx); await settle();
    respond('/api/me', ME); respond('/api/dashboard/summary', SUMMARY); await settle();  // load 1 waits on /api/top
    ctx.go('/app'); await settle();
    respond('/api/dashboard/summary', SUMMARY); await settle();                          // load 2 waits on /api/top
    // the newer load's /api/top answers first, then the older one's
    respond('/api/top', { servers: [{ server_id: 'n', name: 'NEW_TOP', overall_risk: 'CRITICAL' }] }, 200, true); await settle();
    respond('/api/top', { servers: [{ server_id: 'o', name: 'OLD_TOP', overall_risk: 'CRITICAL' }] }); await settle();
  },
};

(async () => {
  let error = null;
  try { await scenarios[scenario](); } catch (e) { error = String(e && e.stack || e); }
  process.stdout.write(JSON.stringify({ title: el('view') && els.pageTitle ? els.pageTitle.textContent : '',
    view: els.view ? els.view.innerHTML : '', results: els.results ? els.results.innerHTML : '', unhandled, error }));
})();

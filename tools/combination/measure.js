#!/usr/bin/env node
/* Measure the combination check on a folder of real MCP client configs.
 *
 *   node tools/combination/measure.js <folder of .json configs> [index.json] [--dump out.json]
 *
 * index.json (optional): [{file, kind, repo}] to report by where a config came from and to hold half
 * of the repositories back. Configs that list the same servers are counted once. Nothing is sent
 * anywhere; raw configs can hold keys, so keep the folder out of the repository.
 * Pass bar (plan of 2026-12-23): under 40% of configs trigger, under 25% of servers unrecognised.
 * The coverage bar was changed after the first measurement to count only servers with a public identity;
 * both figures are printed.
 */
'use strict';
const fs = require('fs'), path = require('path'), crypto = require('crypto');
const CW = require(path.join(__dirname, '..', '..', 'app', 'static', 'combination_warning.js'));
const TABLE = JSON.parse(fs.readFileSync(path.join(__dirname, '..', '..', 'app', 'static', 'combination_roles.json'), 'utf8'));

// The page accepts strict JSON only, so only strict JSON is counted.
function parse(text) { try { return JSON.parse(text.replace(/^\uFEFF/, '')); } catch (e) { return null; } }
function rerun(row, opts) {
  // The same check with one thing changed: name guesses dropped, or weak roles counted as strong.
  const table = Object.assign({}, TABLE);
  if (opts.listedOnly) { table.name_rules = []; table.derived = {}; }
  if (opts.noDerived) table.derived = {};
  if (opts.weak) {
    const up = roles => Object.fromEntries(Object.entries(roles).map(([k, v]) => [k, ['strong', v[1]]]));
    table.servers = Object.fromEntries(Object.entries(TABLE.servers).map(([k, v]) => [k, Object.assign({}, v, { roles: up(v.roles) })]));
    table.name_rules = TABLE.name_rules.map(r => Object.assign({}, r, { roles: up(r.roles) }));
  }
  return CW.assess(row.data, table).level === 'warning';
}
// A server has a public identity when the config names a package, an image, a repository or a web host for it.
const isPublic = e => e.kind !== 'local' && e.kind !== 'other';
const pct = (a, b) => b ? (100 * a / b).toFixed(1) + '%' : 'n/a';

const dir = process.argv[2];
if (!dir) { console.error('usage: measure.js <folder> [index.json] [--dump out.json]'); process.exit(2); }
const dumpAt = process.argv.indexOf('--dump');
const indexArg = process.argv[3] && process.argv[3] !== '--dump' ? process.argv[3] : null;
const meta = {};
if (indexArg) for (const it of JSON.parse(fs.readFileSync(indexArg, 'utf8'))) if (it.file) meta[it.file] = it;

const seen = new Set(), rows = [];
let unreadable = 0, empty = 0, repeated = 0;
for (const f of fs.readdirSync(dir).filter(x => x.endsWith('.json')).sort()) {
  const data = parse(fs.readFileSync(path.join(dir, f), 'utf8'));
  if (!data) { unreadable++; continue; }
  const servers = CW.serversOf(data);
  if (!servers.length) { empty++; continue; }
  const sig = servers.map(([n, s]) => n + '|' + CW.identify(String(n), s).ids.filter(i => i[0] !== '?').join(',')).sort().join(';');
  if (seen.has(sig)) { repeated++; continue; }
  seen.add(sig);
  const m = meta[f.replace(/\.json$/, '')] || {};
  const group = m.repo || f;
  const held = parseInt(crypto.createHash('sha1').update(group).digest('hex').slice(0, 2), 16) % 2 === 1;
  rows.push({ file: f, kind: m.kind || 'all', held, data, result: CW.assess(data, TABLE) });
}
console.log(`files read: ${rows.length + unreadable + empty + repeated}; not JSON: ${unreadable}; no servers: ${empty}; same servers as another: ${repeated}; counted: ${rows.length}`);

function report(title, set) {
  const multi = set.filter(r => r.result.servers > 1);
  const ent = set.flatMap(r => r.result.entries), entM = multi.flatMap(r => r.result.entries);
  const n = (list, fn) => list.filter(fn).length;
  console.log(`\n== ${title}: ${set.length} configs, ${multi.length} with two or more servers, ${ent.length} server entries`);
  const trig = r => r.result.level === 'warning';
  const poss = r => r.result.level === 'possible';
  console.log(`warning shown:           ${pct(n(set, trig), set.length)} of all configs; ${pct(n(multi, trig), multi.length)} of configs with two or more servers`);
  console.log(`possible chain (needs a name guess or an automatically read description; a quieter note): ${pct(n(set, poss), set.length)} / ${pct(n(multi, poss), multi.length)}`);
  console.log(`  kind: spread over servers ${n(set, r => trig(r) && r.result.kind === 'spread')}, new target for a server that holds all three ${n(set, r => trig(r) && r.result.kind === 'new_target')}`);
  console.log(`  if weak roles counted: ${pct(n(set, r => rerun(r, { weak: 1 })), set.length)} / ${pct(n(multi, r => rerun(r, { weak: 1 })), multi.length)}`);
  for (const [label, test] of [['2 servers', k => k === 2], ['3 or 4', k => k === 3 || k === 4], ['5 to 7', k => k >= 5 && k <= 7], ['8 or more', k => k >= 8]]) {
    const g = multi.filter(r => test(r.result.servers));
    console.log(`  configs with ${label}: ${pct(n(g, trig), g.length)} (${n(g, trig)}/${g.length})`);
  }
  const full = multi.filter(r => r.result.unrecognised.length === 0);
  console.log(`  configs where every server is recognised: ${pct(n(full, trig), full.length)} (${n(full, trig)}/${full.length})`);
  console.log(`one server holds all three alone (named, not a combination): ${pct(n(set, r => r.result.solo.length), set.length)} of all configs`);
  const quiet = multi.filter(r => !trig(r));
  console.log(`no warning, two or more servers: ${quiet.length}; of those "not completed" (something unrecognised) ${pct(n(quiet, r => r.result.unrecognised.length), quiet.length)}`);
  for (const [label, list] of [['all configs', ent], ['configs with two or more servers', entM]]) {
    const pub = list.filter(isPublic);
    console.log(`servers in ${label}: hand-read ${pct(n(list, e => e.basis === 'listed'), list.length)}; description read, a role stated ${pct(n(list, e => e.basis === 'derived' && Object.keys(e.roles).length), list.length)}; description read, no role stated ${pct(n(list, e => e.basis === 'derived' && !Object.keys(e.roles).length), list.length)}; by name ${pct(n(list, e => e.basis === 'name'), list.length)}`);
    console.log(`  ORIGINAL BAR, unrecognised share of all servers: ${pct(n(list, e => !e.basis), list.length)}`);
    console.log(`  CHANGED BAR, unrecognised share of servers with a public identity: ${pct(n(pub, e => !e.basis), pub.length)} (${pub.length} of ${list.length} servers have one)`);
  }
  const kinds = {};
  ent.filter(e => !e.basis).forEach(e => { kinds[e.kind] = (kinds[e.kind] || 0) + 1; });
  console.log('unrecognised by how they run: ' + Object.entries(kinds).sort((a, b) => b[1] - a[1]).map(([k, v]) => `${k} ${pct(v, n(ent, e => !e.basis))}`).join(', '));
}
report('all', rows);
if (indexArg) {
  report('tuning half (the role list was written against these)', rows.filter(r => !r.held));
  report('held-back half (not looked at while writing the list)', rows.filter(r => r.held));
  for (const k of [...new Set(rows.map(r => r.kind))].sort()) report('held-back half, ' + k, rows.filter(r => r.held && r.kind === k));
}
if (dumpAt > 0) fs.writeFileSync(process.argv[dumpAt + 1], JSON.stringify(rows.map(r => ({ file: r.file, kind: r.kind, held: r.held, triggered: r.result.triggered, level: r.result.level, why: r.result.kind, solo: r.result.solo.map(x => x.name), confidence: r.result.confidence, entries: r.result.entries.map(e => ({ name: e.name, kind: e.kind, basis: e.basis, key: e.key, matched: e.matched, roles: Object.fromEntries(Object.entries(e.roles).map(([k, v]) => [k, v[0]])) })) }))));

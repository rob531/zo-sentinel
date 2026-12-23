/* Combination check for "Scan my config".
 *
 * A rating describes one server. This asks a different question of the whole config: does one agent
 * hold all three of
 *   untrusted_input  text written by strangers reaches the agent (web pages, inbound mail, public issues)
 *   private_data     the agent can read things worth stealing (files, databases, mail, private repos)
 *   way_out          the agent can send data to a place a stranger can read (any URL, any address)
 *
 * Two findings, kept apart:
 *   chain  the three roles are spread over more than one server, or a second server gives a server
 *          that already holds all three something new to steal. This is the combination warning.
 *   solo   one server holds all three by itself. Named, not counted as a combination.
 *
 * Runs in the browser. Nothing in this file sends or stores anything: it reads the pasted config and
 * the public role list (combination_roles.json) and returns a plain object. Pasted keys never leave
 * the page. Loaded by the page only when the server renders COMBINATION_WARNING on; the same file
 * runs under Node for the tests and the measurement in tools/combination/.
 */
(function (root) {
  'use strict';

  var ROLES = ['untrusted_input', 'private_data', 'way_out'];
  var GIT_RX = /(?:^|[\/@.])(github\.com|gitlab\.com|bitbucket\.org)[\/:]([A-Za-z0-9_.-]+)\/([A-Za-z0-9_.-]+)/i;
  var SHELLS = { cmd: 1, sh: 1, bash: 1, zsh: 1, fish: 1, powershell: 1, pwsh: 1, env: 1, sudo: 1, arch: 1 };
  var NPX = { npx: 1, bunx: 1, pnpx: 1, pnx: 1 };
  // Tools that set up an environment and then run another command, which is the server.
  var PASS = { 'dotenv-cli': 1, dotenv: 1, envmcp: 1, infisical: 1, varlock: 1, doppler: 1, op: 1, 'mcp-compressor': 1,
    'caveman-shrink': 1, wsl: 1, setpriv: 1, mise: 1, direnv: 1, nix: 1, 'nix-shell': 1, devbox: 1, 'aws-vault': 1, chamber: 1, sops: 1 };
  var NPM_SUB = { pnpm: 'dlx', yarn: 'dlx', npm: 'exec', bun: 'x' };
  var RUNTIMES = { node: 1, nodejs: 1, python: 1, py: 1, deno: 1, bun: 1, tsx: 1, 'ts-node': 1, java: 1,
    dotnet: 1, ruby: 1, php: 1, go: 1, cargo: 1, fastmcp: 1, mcp: 1, dart: 1, swift: 1, bundle: 1 };
  var ENV_TOOLS = { uv: 1, conda: 1, poetry: 1, pdm: 1, hatch: 1, rye: 1, mamba: 1 };
  // A wrapper runs another server: the server it wraps is the identity, not the wrapper.
  var WRAPPERS = { supergateway: 1, 'mcp-proxy': 1, 'mcp-remote': 1, '@smithery/cli': 1, 'mcp-server-proxy': 1 };
  var BOOL_FLAGS = { '-y': 1, '--yes': 1, '-q': 1, '--quiet': 1, '-i': 1, '--rm': 1, '-it': 1, '-t': 1, '-d': 1,
    '--no-install': 1, '--ignore-existing': 1, '--verbose': 1, '--no-cache': 1, '--offline': 1,
    '--isolated': 1, '--refresh': 1, '-U': 1, '--upgrade': 1, '--native-tls': 1, '--no-progress': 1,
    '--init': 1, '--privileged': 1, '--interactive': 1, '--tty': 1, '--stdio': 1, '--no-sync': 1, '--frozen': 1,
    '--locked': 1, '--no-project': 1, '--no-dev': 1, '--silent': 1, '--prefer-offline': 1, '-u': 1, '-B': 1,
    '--experimental-strip-types': 1, '--no-warnings': 1, '--enable-source-maps': 1, '--read-only': 1 };
  var NOISE = { mcp: 1, server: 1, servers: 1, index: 1, main: 1, dist: 1, build: 1, src: 1, js: 1, mjs: 1, cjs: 1,
    ts: 1, py: 1, bin: 1, lib: 1, app: 1, node: 1, modules: 1, users: 1, user: 1, home: 1, local: 1, usr: 1,
    opt: 1, the: 1, my: 1, api: 1, www: 1, com: 1, io: 1, ai: 1, dev: 1, org: 1, net: 1, latest: 1, cli: 1,
    tool: 1, tools: 1, stdio: 1, sse: 1, http: 1, https: 1, exe: 1, cmd: 1, run: 1, start: 1, out: 1 };
  // A name with one of these words is about documentation or a demo, whatever else it mentions.
  var ABOUT = { docs: 1, doc: 1, documentation: 1, knowledge: 1, learn: 1, example: 1, examples: 1, demo: 1,
    tutorial: 1, sample: 1, template: 1, algebra: 1, test: 1, mock: 1 };

  function str(x) { return typeof x === 'string' ? x : ''; }
  function base(p) { return str(p).split(/[\\\/]/).pop().toLowerCase().replace(/\.(exe|cmd|bat|sh|ps1)$/, ''); }
  function runtimeName(c) { return c.replace(/[0-9.]+$/, '').replace(/w$/, '') || c; }

  /* A package, image or module name without its version: '@a/b@1.2' -> '@a/b', 'x==1.0' -> 'x',
     'mcp/fetch:latest' -> 'mcp/fetch', 'pkg[extra]' -> 'pkg'. */
  function bare(tok) {
    var t = str(tok).trim().toLowerCase();
    if (!t) return '';
    t = t.replace(/@sha256:[0-9a-f]+$/, '');
    var at = t.lastIndexOf('@');
    if (at > 0) t = t.slice(0, at);
    t = t.replace(/\[[^\]]*\]/g, '').replace(/[=<>~!]=?[^=<>~!]*$/, '');
    if (!/^[a-z]+:\/\//.test(t) && !/^[a-z]:[\\\/]/.test(t)) t = t.replace(/:[a-z0-9._-]+$/, '');
    return t;
  }
  function looksLikeName(t) { return /^(@[a-z0-9_.~-]+\/)?[a-z0-9][a-z0-9_.~-]*(\/[a-z0-9_.~-]+)*$/.test(t); }
  function hostOf(s) {
    if (!/^(https?|wss?):\/\//i.test(str(s))) return '';
    try { return new URL(s).hostname.toLowerCase(); } catch (e) { return ''; }
  }
  function isPath(a) { return /^(\.{0,2}|~|[a-z]:)?[\\\/]/i.test(a) || /\.(js|mjs|cjs|ts|py|jar|dll|rb|php|sh)$/i.test(a); }
  /* The first argument that is not a flag or a flag's value. An unknown "--flag value" pair is
     skipped as a pair when something else follows it, so a key passed as a flag's value is never
     taken for the package name. */
  function firstPlain(list) {
    for (var j = 0; j < list.length; j++) {
      var a = list[j];
      if (a.charAt(0) !== '-') return { tok: a, at: j };
      if (a.indexOf('=') >= 0 || BOOL_FLAGS[a]) continue;
      var next = list[j + 1];
      if (next == null || next.charAt(0) === '-') continue;
      if (j + 2 < list.length) j++;
    }
    return null;
  }

  /* What a config entry runs, read from the entry alone.
     -> {ids: [names to look up], words: [words for the name rules], kind, readOnly} */
  function identify(name, spec) {
    spec = spec && typeof spec === 'object' ? spec : {};
    var ids = [], pathy = [], kind = 'other', depth = 0;
    var args = Array.isArray(spec.args) ? spec.args.filter(function (a) { return typeof a === 'string'; }) : [];
    var cmdline = str(spec.command).trim();
    var argv = (cmdline ? [cmdline] : []).concat(args);
    // A whole command line in one string: "npx -y pkg", or the argument of sh -c.
    argv = argv.reduce(function (acc, a) {
      return acc.concat(/\s/.test(a) && !isPath(a) && !/^[a-z]+:\/\//i.test(a) ? a.split(/\s+/).filter(Boolean) : [a]);
    }, []);
    // "source ~/.env && npx -y pkg": the server is the last command in the line.
    for (var k = argv.length - 1; k >= 0; k--) if (/^(&&|;|\|\|)$/.test(argv[k])) { argv = argv.slice(k + 1); break; }

    function fromPath(p) {
      // .../node_modules/@scope/name/dist/index.js is that package.
      var m = /node_modules[\\\/]((?:@[^\\\/]+[\\\/])?[^\\\/]+)[\\\/]/i.exec(p);
      if (m) { ids.push(m[1].replace(/\\/g, '/').toLowerCase()); kind = 'package'; } else pathy.push(p);
    }
    function passOn(rest) {
      // The server is what follows "--", or else the first launcher or path among the arguments.
      kind = 'local';
      var at = rest.indexOf('--'), j;
      if (at >= 0) { resolve(rest.slice(at + 1)); return; }
      for (j = 0; j < rest.length; j++) {
        var c = base(rest[j]);
        if (NPX[c] || c === 'uvx' || c === 'docker' || ENV_TOOLS[c] || NPM_SUB[c] || RUNTIMES[runtimeName(c)] || SHELLS[c] || (rest[j].charAt(0) !== '-' && (j === 0 || rest[j - 1].charAt(0) !== '-') && /[\\\/]/.test(rest[j]) && !/^[a-z]+:\/\//i.test(rest[j]))) { resolve(rest.slice(j)); return; }
      }
    }
    function resolve(av) {
      if (depth++ > 5) return;
      while (av.length && (SHELLS[base(av[0])] || /^[A-Za-z_][A-Za-z0-9_]*=/.test(av[0]) || /^[-\/][a-z]$/i.test(av[0]) || av[0] === 'exec')) av = av.slice(1);
      if (!av.length) return;
      var cmd = base(av[0]), rest = av.slice(1), hit, i;
      if (PASS[cmd]) { passOn(rest); return; }
      if (NPM_SUB[cmd] && rest[0] === NPM_SUB[cmd]) { rest = rest.slice(1); cmd = 'npx'; }
      else if (NPM_SUB[cmd] || cmd === 'make') {            // npm run start, pnpm --dir x dev: a local project
        kind = 'local';
        ['--prefix', '--dir', '-C', '--cwd'].forEach(function (f) { i = rest.indexOf(f); if (i >= 0 && rest[i + 1]) pathy.push(rest[i + 1]); });
        return;
      }
      if (cmd === 'uv' && rest.indexOf('tool') >= 0 && rest[rest.indexOf('tool') + 1] === 'run') { rest = rest.slice(rest.indexOf('tool') + 2); cmd = 'uvx'; }
      if (cmd === 'pipx' && rest[0] === 'run') { rest = rest.slice(1); cmd = 'uvx'; }
      if (NPX[cmd] || cmd === 'uvx') {
        kind = 'package';
        var named = null;
        rest.forEach(function (a, j) {
          var m = /^(--package|-p|--from)(?:=(.+))?$/.exec(a);
          if (m && !named) named = m[2] || rest[j + 1] || null;
        });
        hit = named ? { tok: named } : firstPlain(rest);
        if (!hit) return;
        var b = bare(hit.tok);
        if (named && PASS[b]) { passOn(rest); return; }
        if (isPath(hit.tok) || GIT_RX.test(hit.tok)) { kind = 'local'; fromPath(hit.tok); }
        else if (PASS[b] && hit.at != null) passOn(rest.slice(hit.at + 1));
        else if (WRAPPERS[b] && hit.at != null) {
          ids.push(b);
          var inner = rest.slice(hit.at + 1).filter(function (a) { return a !== 'run' && a !== '--stdio' && a !== '--'; });
          if (inner.length && !/^[a-z]+:\/\//i.test(inner[0])) {
            if (b === '@smithery/cli') { var s = firstPlain(inner); if (s && looksLikeName(bare(s.tok))) ids.unshift(bare(s.tok)); } else resolve(inner);
          }
        } else if (hit.at != null && (NPX[b] || RUNTIMES[runtimeName(b)] || ENV_TOOLS[b])) resolve(rest.slice(hit.at));
        else if (looksLikeName(b)) ids.push(b);
      } else if (cmd === 'docker' || cmd === 'podman' || cmd === 'nerdctl') {
        kind = 'image';
        if (rest[0] === 'exec' || rest[0] === 'compose') { kind = 'local'; return; }   // a container the user already runs
        if (rest[0] === 'mcp') { kind = 'other'; return; }                               // a gateway to servers chosen elsewhere
        i = rest.indexOf('run');
        hit = firstPlain(i >= 0 ? rest.slice(i + 1) : rest);
        if (hit && looksLikeName(bare(hit.tok))) ids.push(bare(hit.tok));
      } else if (ENV_TOOLS[cmd]) {
        kind = 'local';
        i = rest.indexOf('--directory'); if (i >= 0 && rest[i + 1]) pathy.push(rest[i + 1]);
        i = rest.indexOf('run');
        var after = i >= 0 ? rest.slice(i + 1) : rest;
        hit = firstPlain(after);
        if (!hit) return;
        if (isPath(hit.tok)) fromPath(hit.tok);
        else if (RUNTIMES[runtimeName(base(hit.tok))] || NPX[base(hit.tok)]) resolve(after.slice(hit.at));
        else if (looksLikeName(bare(hit.tok))) ids.push(bare(hit.tok));
      } else if (RUNTIMES[runtimeName(cmd)]) {
        kind = 'local';
        i = rest.indexOf('-m');
        if (i >= 0 && rest[i + 1]) { ids.push(bare(rest[i + 1])); return; }
        hit = firstPlain(rest);
        if (hit && (hit.tok === 'run' || hit.tok === 'dev')) hit = firstPlain(rest.slice(hit.at + 1));
        if (hit) fromPath(hit.tok);
      } else {
        kind = /[\\\/]/.test(av[0]) ? 'local' : 'binary';
        if (kind === 'local') fromPath(av[0]); else if (looksLikeName(cmd)) ids.push(cmd);
        if (WRAPPERS[cmd]) resolve(rest.filter(function (a) { return a !== '--stdio' && a !== '--'; }));
      }
    }
    resolve(argv);
    // Addresses: the entry's own url, and any address or repository among the arguments.
    [spec.url, spec.serverUrl, spec.httpUrl, spec.endpoint].concat(args).forEach(function (a) {
      a = str(a);
      var g = GIT_RX.exec(a.split(/[?#]/)[0]);
      if (g) { ids.push((g[1] + '/' + g[2] + '/' + g[3].replace(/\.git$/i, '')).toLowerCase()); return; }
      var h = hostOf(a);
      if (h && h !== 'localhost' && !/^(127\.|0\.0\.0\.0|\[?::1|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)/.test(h) &&
          !/\.(local|internal|lan|example|test)$|^example\.|\.example\.com$/.test(h)) {
        ids.push('host:' + h);
        if (!cmdline) kind = 'hosted';
      }
    });
    // A bridge to something on this machine or network has no public identity.
    if (ids.length && ids.every(function (id) { return WRAPPERS[id]; }) && kind === 'package') kind = 'local';
    ids = ids.filter(function (id) { return !WRAPPERS[id]; }).concat(ids.filter(function (id) { return WRAPPERS[id]; }));

    // Words come from the entry's name, its identity and a local script's own folder: never from
    // other arguments, flag values, env or headers.
    var words = {};
    function addWords(text, lastSegments) {
      var segs = str(text).toLowerCase().split(/[\\\/]/).filter(Boolean);
      if (lastSegments) segs = segs.slice(-lastSegments).filter(function (x) { return !/^(github|gitlab|bitbucket|git|files|desktop|documents|downloads)$/.test(x); });
      var ws = segs.join(' ').split(/[^a-z0-9]+/).filter(Boolean);
      ws.forEach(function (w, n) {
        if (w.length > 1 && !NOISE[w] && !/^\d+$/.test(w)) words[w] = 1;
        if (n + 1 < ws.length) words[w + ws[n + 1]] = 1;
      });
    }
    // Registry-style names (io.github.owner/server) say where a server is published, not what it is.
    addWords(str(name).replace(/\b(io|com)\.(github|gitlab)\.[a-z0-9_.-]+\//ig, ''));
    ids.forEach(function (id) { if (!WRAPPERS[id]) addWords(id.replace(/^host:/, '').replace(/^(github\.com|gitlab\.com|bitbucket\.org|ghcr\.io|docker\.io)\//, '')); });
    pathy.forEach(function (p) { addWords(p, 2); });

    // A read-only setting written in the entry itself.
    var env = spec.env && typeof spec.env === 'object' ? spec.env : {};
    var headers = spec.headers && typeof spec.headers === 'object' ? spec.headers : {};
    function yes(v) { return v === true || /^(1|true|yes|on)$/i.test(str(v)); }
    var readOnly = args.some(function (a) { return /^--?read[-_]?only(=true)?$/i.test(a); }) ||
      Object.keys(env).some(function (key) { return /READ_?ONLY/i.test(key) && yes(env[key]); }) ||
      Object.keys(headers).some(function (key) { return /read-?only/i.test(key) && yes(headers[key]); }) ||
      /\/readonly(\/|$|\?)|[?&]read[-_]?only=(true|1)(&|$)/i.test(str(spec.url) || str(spec.serverUrl) || str(spec.httpUrl)) ||
      args.some(function (a) { return /^https?:\/\/[^?]*\?(.*&)?read[-_]?only=(true|1)(&|$)/i.test(a); });
    // The registry a package launcher pulls from, and a mode named on the command line: two things that
    // change what the same name can do.
    var registry = kind === 'package' ? (/(^|\s)(uvx|pipx)(\s|$)/.test(argv.map(base).join(' ')) ? 'pypi' : 'npm') : null;
    var ctxAt = args.indexOf('--context'), mode = ctxAt >= 0 && /^[a-z][a-z-]{0,30}$/.test(str(args[ctxAt + 1])) ? args[ctxAt + 1] : null;
    return { ids: ids, words: Object.keys(words), kind: kind, readOnly: readOnly, registry: registry, mode: mode };
  }

  function off(spec) {
    if (!spec || typeof spec !== 'object') return false;
    return spec.disabled === true || /^true$/i.test(str(spec.disabled)) || spec.enabled === false || /^false$/i.test(str(spec.enabled));
  }
  function serversOf(data) {
    data = data && typeof data === 'object' ? data : {};
    var blocks = data.mcpServers || data.servers || {};
    var items = Array.isArray(blocks)
      ? blocks.map(function (b, i) { return [b && typeof b.name === 'string' && b.name ? b.name : 'server_' + i, b]; })
      : (blocks && typeof blocks === 'object' ? Object.keys(blocks).map(function (k) { return [k, blocks[k]]; }) : []);
    // "_comment", "_disabled_x", "//note": a key people use to park an entry, not a running server.
    return items.filter(function (it) { return !off(it[1]) && !/^(_|\/\/|#|disabled[-_ ])/i.test(it[0]); });
  }

  /* Roles for one entry: the public list first (what the server's own documentation says), then the
     name rules (a guess from the name, marked as such). */
  function rolesFor(ident, table) {
    var servers = table.servers || {}, aliases = table.aliases || {}, i, key;
    function lookup(k) {
      return Object.prototype.hasOwnProperty.call(servers, k) ? k
        : (Object.prototype.hasOwnProperty.call(aliases, k) ? aliases[k] : null);
    }
    for (i = 0; i < ident.ids.length; i++) {
      key = (ident.registry && lookup(ident.registry + ':' + ident.ids[i])) || lookup(ident.ids[i]) || lookup(ident.ids[i].replace(/_/g, '-'));
      if (key) return { basis: 'listed', key: key, label: servers[key].label || key, roles: servers[key].roles || {} };
    }
    // Next, roles read automatically from the package's own published description (kept with the quote).
    var derived = table.derived || {};
    for (i = 0; i < ident.ids.length; i++) {
      if (Object.prototype.hasOwnProperty.call(derived, ident.ids[i])) {
        return { basis: 'derived', key: 'derived:' + ident.ids[i], label: null, roles: derived[ident.ids[i]].roles || {} };
      }
    }
    var roles = {}, matched = [], has = {};
    ident.words.forEach(function (w) { has[w] = 1; });
    if (!ident.words.some(function (w) { return ABOUT[w]; })) {
      (table.name_rules || []).forEach(function (rule) {
        var w = rule.words.filter(function (x) { return has[x]; })[0];
        if (!w) return;
        matched.push(w);
        ROLES.forEach(function (r) {
          if (rule.roles[r] && (!roles[r] || (roles[r][0] !== 'strong' && rule.roles[r][0] === 'strong'))) roles[r] = rule.roles[r];
        });
      });
    }
    if (matched.length) return { basis: 'name', key: 'name:' + matched.sort().join('+'), label: null, roles: roles, matched: matched };
    return { basis: null, key: null, label: null, roles: {} };
  }

  /* -> {servers, recognised, unrecognised, entries, solo, triggered, kind, chain, confidence, statement} */
  function assess(data, table) {
    var closes = table.read_only_closes || [];
    var entries = serversOf(data).map(function (it, n) {
      var ident = identify(it[0], it[1]);
      var r = rolesFor(ident, table);
      var roles = {};
      ROLES.forEach(function (role) { if (r.roles[role]) roles[role] = r.roles[role]; });
      var modes = (table.mode_closes || {})[r.key] || [];
      var readOnly = r.basis === 'listed' && roles.way_out && roles.way_out[0] === 'strong' &&
        ((ident.readOnly && closes.indexOf(r.key) >= 0) || (ident.mode && modes.indexOf(ident.mode) >= 0));
      if (readOnly) roles.way_out = ['weak', 'set to read-only in this config'];
      return { n: n, name: it[0], kind: ident.kind, basis: r.basis, label: r.label, key: r.key, roles: roles, matched: r.matched || [], readOnly: !!readOnly };
    });
    function strong(e, role) { return !!(e.roles[role] && e.roles[role][0] === 'strong'); }
    function holders(list, role) { return list.filter(function (e) { return strong(e, role); }); }
    function family(e) {
      return e.basis === 'listed' ? String(e.label).toLowerCase().split(/[^a-z0-9]+/)[0] : (e.matched.slice().sort()[0] || e.key);
    }
    function find(pool) {
      // Two entries for the same product are one server here.
      var seenKey = {}, products = pool.filter(function (e) {
        var id = e.key + (e.readOnly ? '|ro' : '');
        if (!e.key || seenKey[id]) return false;
        seenKey[id] = 1; return true;
      });
      var solo = products.filter(function (e) { return ROLES.every(function (r) { return strong(e, r); }); });
      var others = products.filter(function (e) { return solo.indexOf(e) < 0; });
      if (ROLES.every(function (r) { return holders(others, r).length; })) return { set: others, why: 'spread', solo: solo };
      if (solo.length) {
        // A second entry for the same product (GitHub listed twice, hosted and local Supabase) is not a new target.
        var soloFamilies = {};
        solo.forEach(function (e) { soloFamilies[family(e)] = 1; });
        var added = holders(products, 'private_data').filter(function (e) { return solo.indexOf(e) < 0 && !soloFamilies[family(e)]; });
        if (added.length || Object.keys(soloFamilies).length > 1) {
          return { set: products.filter(function (e) { return solo.indexOf(e) >= 0 || !soloFamilies[family(e)]; }), why: 'new_target', solo: solo };
        }
      }
      return { set: null, why: null, solo: solo };
    }
    // A warning rests only on entries a person read. A chain that needs an automatically read
    // description or a guess from a name is a weaker finding, reported apart as "possible".
    var documented = find(entries.filter(function (e) { return e.basis === 'listed'; }));
    var found = documented.set ? documented : find(entries);
    var level = documented.set ? 'warning' : (found.set ? 'possible' : null);
    var chainSet = found.set, why = found.why, solo = find(entries).solo;
    var out = {
      servers: entries.length,
      recognised: entries.filter(function (e) { return e.basis; }).length,
      unrecognised: entries.filter(function (e) { return !e.basis; }).map(function (e) { return e.name; }),
      entries: entries,
      solo: solo.map(function (e) { return { name: e.name, label: e.label, basis: e.basis }; }),
      triggered: !!chainSet, level: level, kind: why, chain: null, confidence: null, statement: null
    };
    if (!chainSet) return out;
    var guessed = level === 'possible', chain = {};
    ROLES.forEach(function (role) {
      chain[role] = holders(chainSet, role).map(function (e) {
        return { name: e.name, label: e.label, basis: e.basis, why: e.roles[role][1] };
      });
    });
    function list(role) { return chain[role].map(function (c) { return c.name + ' (' + c.why + ')'; }).join('; '); }
    out.chain = chain;
    var browsers = table.browser_tools || [];
    var onlyBrowser = chain.untrusted_input.length > 0 && holders(chainSet, 'untrusted_input').every(function (e) { return browsers.indexOf(e.key) >= 0; });
    out.browser_only = onlyBrowser;
    out.confidence = guessed ? 'low' : 'medium';
    out.statement = {
      attack: 'Text written by someone else could tell the agent to read private data and send it out.',
      target: 'What this agent can read: ' + list('private_data') + '.',
      protection_observed: 'We looked for a read-only setting on these servers in your config and found none. Outside text can come in through ' +
        list('untrusted_input') + '. Data can leave through ' + list('way_out') +
        '. Approval prompts in your client may still stop this; a config file does not show them.' +
        (onlyBrowser ? ' This applies when the browser is pointed at pages you do not control. If it only ever opens your own app, outside text has no way in here.' : ''),
      confidence: guessed
        ? 'Very low: for at least one of these servers we only have a guess from its name or an automatic reading of its description.'
        : 'Medium: taken from what each server\'s own documentation says it does. We did not test your setup.',
      next_step: why === 'spread'
        ? 'Any one of these breaks the chain: run the outside-text servers and the private-data servers in separate agents, limit where data can be sent, or keep approval on for the sending tools.'
        : 'To narrow this: keep the other private-data servers in a separate agent from ' + out.solo.map(function (s) { return s.name; }).join(', ') +
          ', set a read-only mode where the server has one, or keep approval on for its writing tools.'
    };
    return out;
  }

  var api = { ROLES: ROLES, bare: bare, identify: identify, serversOf: serversOf, rolesFor: rolesFor, assess: assess };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.CombinationWarning = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);

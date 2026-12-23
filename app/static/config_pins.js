/* Version pins in a pasted MCP config: keep them instead of throwing them away.
 *
 * What it does
 *   Reads each entry of a config ("mcpServers" / "servers") and returns, per entry, the package or
 *   image it launches AND the version text written after the name (@1.2.3, ==1.0, :tag, @sha256:...,
 *   git commit), sorted into a kind: EXACT, DIGEST, COMMIT, VERSION_TAG, RANGE, FLOATING_TAG, NONE,
 *   NOT_APPLICABLE or UNREAD. It also writes one low-key note when a package runner (npx, uvx, ...)
 *   is given no fixed version and the same entry is handed an env or header key whose NAME looks
 *   like a credential.
 *
 * Findings implemented: I-049 (pin kinds; the pin is kept, not discarded), I-061 chain E with the
 *   cross-check's required changes (wording "can pull a newer release when nothing is cached or the
 *   cache is refreshed"; runner-correct syntax; pinning reduces and does not remove the exposure;
 *   the key-name and exact-pin rules are written out below), I-046 (a pre-release is an exact
 *   version; a dist-tag other than "latest" is still a moving tag).
 *
 * Report-only and off: a pure module with no DOM, no network, no storage and no clock unless the
 *   caller gives no date. No page loads it and the app does not serve it. It reads key NAMES only:
 *   a value from env or headers is never read into the result. It is not a rating, does not feed
 *   one, and says nothing about whether a package is good or bad.
 *
 * What it does not read (always repeated in the result, so that an empty result is not an
 *   all-clear): key values, keys passed as command-line arguments or kept in files, the version
 *   actually installed or cached on the machine, any advisory list, and launch lines it cannot
 *   follow (those are listed under not_read, never counted as fixed).
 *
 * Rules, stated before the code
 *   Exact pin, npm runners:  name@X.Y.Z with optional -prerelease / +build (a leading "v" is
 *     accepted and dropped for the normalised form). "1", "1.2", ^ ~ > < * x ranges are RANGE.
 *     Any other word after "@" is a dist-tag and is FLOATING_TAG ("latest", "next", "beta").
 *   Exact pin, Python runners:  name==V or name===V with no "*", or name@V where V has at least
 *     two numeric parts. >= <= ~= != < > and "==1.*" are RANGE. "@latest" is FLOATING_TAG.
 *     "@1" (one number) is UNREAD: we do not know how the runner resolves it.
 *   Images:  @sha256:<64 hex> is DIGEST. A tag that starts like a version is VERSION_TAG (a tag
 *     can be moved, so it is not counted as fixed and not counted as floating). Any other tag is
 *     FLOATING_TAG, no tag is NONE.
 *   Git sources:  @<40 hex> or #<40 hex> is COMMIT; another ref is VERSION_TAG or FLOATING_TAG.
 *   Credential-like key name:  split the name into words at non-alphanumerics and at camelCase
 *     humps; it matches when one word is in KEY_WORDS, or two neighbours join to one ("api"+"key"
 *     is not needed, "key" already matches; "access"+"token" likewise). KEYBOARD, MONKEY, PATH,
 *     PORT, NODE_ENV do not match. A ..._URL name does not match even though a URL can carry a
 *     password: that is listed in "limits".
 *   Not guessed (the entry lands on UNREAD and the result on "incomplete"): a launch line with more
 *     than one command (&& ; | $( ) or more than one package (--package twice, --with, -c); a flag
 *     this file does not know followed by a plain word; "env" or "headers" that is not an object.
 *   A git source started through a package runner with no ref or a moving ref gets the same note.
 *   The note is written only when BOTH halves are present: kind is NONE, FLOATING_TAG or RANGE on
 *     a package runner, AND at least one credential-like key name. Either half alone is silent.
 *
 * Undo: delete this file and its test (tests/test_config_pins.py); nothing else refers to it.
 */
(function (root) {
  'use strict';

  function tbl(o) { var t = Object.create(null); Object.keys(o).forEach(function (k) { t[k] = o[k]; }); return t; }
  var KINDS = ['EXACT', 'DIGEST', 'COMMIT', 'VERSION_TAG', 'RANGE', 'FLOATING_TAG', 'NONE', 'NOT_APPLICABLE', 'UNREAD'];
  var FLOATING = tbl({ NONE: 1, FLOATING_TAG: 1, RANGE: 1 });
  var FIXED = tbl({ EXACT: 1, DIGEST: 1, COMMIT: 1 });

  var WRAP = tbl({ cmd: 1, sh: 1, bash: 1, zsh: 1, fish: 1, powershell: 1, pwsh: 1, env: 1, sudo: 1, arch: 1, wsl: 1, exec: 1 });
  var NPX = tbl({ npx: 1, bunx: 1, pnpx: 1 });
  var NPM_SUB = tbl({ pnpm: ['dlx'], yarn: ['dlx'], npm: ['exec', 'x'], bun: ['x'] });
  var CONTAINER = tbl({ docker: 1, podman: 1, nerdctl: 1 });
  var BOOL_FLAGS = tbl({ '-y': 1, '--yes': 1, '-q': 1, '--quiet': 1, '-i': 1, '--rm': 1, '-it': 1, '-t': 1, '-d': 1,
    '--no-install': 1, '--ignore-existing': 1, '--verbose': 1, '--no-cache': 1, '--offline': 1, '--isolated': 1,
    '--refresh': 1, '-U': 1, '--upgrade': 1, '--native-tls': 1, '--no-progress': 1, '--init': 1, '--privileged': 1,
    '--interactive': 1, '--tty': 1, '--silent': 1, '--prefer-offline': 1, '--read-only': 1, '--no': 1, '-n': 1 });
  // Flags that take the next argument as their value.
  var VALUE_FLAGS = tbl({
    npm: tbl({ '--registry': 1, '--cache': 1, '--node-options': 1, '--prefix': 1 }),
    pypi: tbl({ '--python': 1, '-p': 1, '--index': 1, '--index-url': 1, '--extra-index-url': 1,
      '--default-index': 1, '--constraints': 1, '--pip-args': 1, '--python-preference': 1 }),
    image: tbl({ '-e': 1, '--env': 1, '-v': 1, '--volume': 1, '-p': 1, '--publish': 1, '--name': 1, '--network': 1,
      '--net': 1, '-w': 1, '--workdir': 1, '--mount': 1, '--env-file': 1, '-u': 1, '--user': 1, '--entrypoint': 1,
      '--platform': 1, '-l': 1, '--label': 1, '--add-host': 1, '--pull': 1, '-m': 1, '--memory': 1, '--cpus': 1,
      '-h': 1, '--hostname': 1, '--cap-add': 1, '--cap-drop': 1, '--security-opt': 1, '--restart': 1, '--tmpfs': 1 })
  });
  var KEY_WORDS = tbl({ key: 1, apikey: 1, token: 1, secret: 1, password: 1, passwd: 1, pwd: 1, pat: 1, credential: 1,
    credentials: 1, auth: 1, authorization: 1, bearer: 1, cookie: 1, dsn: 1, accesstoken: 1, privatekey: 1,
    keys: 1, secrets: 1, passwords: 1, passphrase: 1, jwt: 1 });

  function str(x) { return typeof x === 'string' ? x : ''; }
  function base(p) { return str(p).split(/[\\\/]/).pop().toLowerCase().replace(/\.(exe|cmd|bat|sh|ps1)$/, ''); }
  function isPath(a) { return /^(\.{1,2}|~|[a-z]:)?[\\\/]/i.test(a) || /^\.{1,2}$/.test(a) || /\.(js|mjs|cjs|ts|py|jar|dll|rb|php|sh|tgz|whl)$/i.test(a); }
  function pin(eco, name, spec, kind, extra) {
    var p = { eco: eco, name: name, spec: spec, kind: kind, version: null, prerelease: false };
    if (extra) Object.keys(extra).forEach(function (k) { p[k] = extra[k]; });
    return p;
  }

  function npmPin(tok) {
    var t = str(tok).trim(), at = t.lastIndexOf('@');
    var name = (at > 0 ? t.slice(0, at) : t).toLowerCase(), spec = at > 0 ? t.slice(at + 1) : '';
    if (!/^(@[a-z0-9_.~-]+\/)?[a-z0-9][a-z0-9_.~-]*$/.test(name)) return pin('npm', null, t, 'UNREAD', { why: 'not a plain npm package name' });
    if (at > 0 && !spec) return pin('npm', name, '', 'UNREAD', { why: 'nothing after "@"' });
    if (!spec) return pin('npm', name, '', 'NONE');
    var m = /^v?(\d+\.\d+\.\d+)(-[0-9A-Za-z.-]+)?(\+[0-9A-Za-z.-]+)?$/.exec(spec);
    if (m) return pin('npm', name, spec, 'EXACT', { version: m[1] + (m[2] || ''), prerelease: !!m[2] });
    if (/^[\^~<>=*]|^v?\d+(\.(\d+|x|\*))*$|\s|\|\|| - |\.x\b|\*/i.test(spec)) return pin('npm', name, spec, 'RANGE');
    if (/^[A-Za-z][A-Za-z0-9._-]*$/.test(spec)) return pin('npm', name, spec, 'FLOATING_TAG');
    return pin('npm', name, spec, 'UNREAD', { why: 'version text not understood' });
  }

  function pypiName(n) { return n.toLowerCase().replace(/\[[^\]]*\]/g, '').replace(/[-_.]+/g, '-'); }
  var PY_VER = /^v?\d+(\.\d+)*((a|b|rc|alpha|beta|c|pre|preview)\.?\d*)?(\.?post\.?\d*)?(\.?dev\.?\d*)?(\+[a-z0-9.]+)?$/i;
  function pypiPin(tok) {
    var t = str(tok).trim().replace(/\s+/g, '');
    var m = /^([A-Za-z0-9][A-Za-z0-9._-]*(?:\[[^\]]*\])?)(.*)$/.exec(t);
    if (!m) return pin('pypi', null, t, 'UNREAD', { why: 'not a plain PyPI package name' });
    var name = pypiName(m[1]), rest = m[2];
    if (!rest) return pin('pypi', name, '', 'NONE');
    function exact(v) {
      v = v.replace(/^v/i, '').toLowerCase();
      return { version: v, prerelease: /(a|b|rc|alpha|beta|c|pre|preview|dev)\.?\d*/.test(v.replace(/\+.*$/, '')) };
    }
    if (rest.charAt(0) === '@') {
      var v = rest.slice(1);
      if (/^latest$/i.test(v)) return pin('pypi', name, rest, 'FLOATING_TAG');
      if (PY_VER.test(v) && /^v?\d+\.\d+/.test(v)) return pin('pypi', name, rest, 'EXACT', exact(v));
      return pin('pypi', name, rest, 'UNREAD', { why: 'text after "@" is not a full version' });
    }
    if (rest.indexOf(',') >= 0 && /^[=<>~!]/.test(rest)) return pin('pypi', name, rest, 'RANGE');
    var e = /^(===?)(.+)$/.exec(rest);
    if (e) {
      if (e[2].indexOf('*') >= 0) return pin('pypi', name, rest, 'RANGE');
      if (PY_VER.test(e[2]) || e[1] === '===') return pin('pypi', name, rest, 'EXACT', exact(e[2]));
      return pin('pypi', name, rest, 'UNREAD', { why: 'version text not understood' });
    }
    if (/^(>=|<=|~=|!=|<|>)\s*[0-9a-z]/i.test(rest)) return pin('pypi', name, rest, 'RANGE');
    return pin('pypi', name, rest, 'UNREAD', { why: 'version text not understood' });
  }

  function imagePin(tok) {
    var t = str(tok).trim().toLowerCase(), d = t.indexOf('@');
    if (!/^[a-z0-9]/.test(t) || /\s/.test(t)) return pin('image', null, t, 'UNREAD', { why: 'not an image reference' });
    if (d >= 0) {
      var digest = t.slice(d + 1), nm = t.slice(0, d).replace(/:[a-z0-9._-]+$/, '');
      if (/^sha256:[0-9a-f]{64}$/.test(digest)) return pin('image', nm, '@' + digest, 'DIGEST', { version: digest });
      return pin('image', nm, '@' + digest, 'UNREAD', { why: 'digest is not sha256 with 64 hex characters' });
    }
    var slash = t.lastIndexOf('/'), colon = t.indexOf(':', slash + 1);
    if (colon < 0) return pin('image', t, '', 'NONE');
    var name = t.slice(0, colon), tag = t.slice(colon + 1);
    if (!/^[a-z0-9_][a-z0-9_.-]{0,127}$/.test(tag)) return pin('image', name, ':' + tag, 'UNREAD', { why: 'tag not understood' });
    if (/^v?\d+(\.\d+)+/.test(tag) || /^v\d+$/.test(tag) || /^\d{4}-?\d{2}-?\d{2}/.test(tag)) return pin('image', name, ':' + tag, 'VERSION_TAG', { version: tag });
    return pin('image', name, ':' + tag, 'FLOATING_TAG');
  }

  function isGit(t) { return /^git\+|^(github|gitlab|bitbucket):[^\/]|^(https?|ssh|git):\/\/[^\s]*\.git([#@]|$)/i.test(t); }
  function gitPin(tok) {
    var t = str(tok).trim(), m = /^(.*?\.git|.*?)(?:[#@]([A-Za-z0-9._\/-]+))?$/.exec(t.replace(/^git\+/i, ''));
    var scheme = /^[a-z+]+:\/\/(?:[^@\/]+@)?/i.exec(t.replace(/^git\+/i, ''));
    var body = scheme ? t.replace(/^git\+/i, '').slice(scheme[0].length) : t.replace(/^git\+/i, '');
    var cut = Math.max(body.lastIndexOf('#'), body.lastIndexOf('@'));
    var ref = cut > 0 ? body.slice(cut + 1) : '', name = (cut > 0 ? body.slice(0, cut) : body).replace(/\.git$/i, '').toLowerCase();
    if (!m || !name) return pin('git', null, t, 'UNREAD', { why: 'git source not understood' });
    ref = ref.replace(/^(commit|semver):/, '');
    if (!ref) return pin('git', name, '', 'NONE');
    if (/^[0-9a-f]{40}$/i.test(ref)) return pin('git', name, ref, 'COMMIT', { version: ref.toLowerCase() });
    if (/^v?\d+(\.\d+)+/.test(ref)) return pin('git', name, ref, 'VERSION_TAG', { version: ref });
    return pin('git', name, ref, 'FLOATING_TAG');
  }

  /* One token and its ecosystem ('npm' | 'pypi' | 'image' | 'git') -> {eco, name, spec, kind, version, prerelease} */
  function parsePin(tok, eco) {
    if (typeof tok !== 'string' || !tok.trim()) return pin(eco || null, null, '', 'UNREAD', { why: 'no package or image named' });
    if (eco === 'git' || ((eco === 'npm' || eco === 'pypi') && isGit(tok))) return gitPin(tok);
    if (eco === 'npm') return npmPin(tok);
    if (eco === 'pypi') return pypiPin(tok);
    if (eco === 'image') return imagePin(tok);
    return pin(null, null, str(tok), 'UNREAD', { why: 'unknown ecosystem' });
  }

  function words(name) {
    return str(name).replace(/([a-z0-9])([A-Z])/g, '$1 $2').toLowerCase().split(/[^a-z0-9]+/).filter(Boolean);
  }
  /* Does this env or header NAME look like a credential? Names only. */
  function keyLike(name) {
    var w = words(name), i;
    for (i = 0; i < w.length; i++) {
      if (KEY_WORDS[w[i]]) return true;
      if (i + 1 < w.length && KEY_WORDS[w[i] + w[i + 1]]) return true;
    }
    return false;
  }

  /* Names of env and header keys of one entry. Values are never read. */
  function keyNames(spec, argv, eco) {
    var names = [], seen = Object.create(null);
    function add(n) { n = str(n).trim(); if (n && !seen[n] && /^[A-Za-z_][A-Za-z0-9_.-]{0,120}$/.test(n)) { seen[n] = 1; names.push(n); } }
    ['env', 'environment', 'headers'].forEach(function (f) {
      var o = spec[f];
      if (o && typeof o === 'object' && !Array.isArray(o)) Object.keys(o).forEach(add);
    });
    if (eco === 'image') {
      argv.forEach(function (a, i) {
        var m = /^(?:--env|-e)=(.+)$/.exec(a);
        var v = m ? m[1] : ((a === '-e' || a === '--env') ? argv[i + 1] : null);
        if (v != null) add(String(v).split('=')[0]);
      });
    }
    return names;
  }

  function firstPlain(list, eco) {
    var vf = VALUE_FLAGS[eco] || tbl({});
    for (var j = 0; j < list.length; j++) {
      var a = list[j];
      if (a === '--') { return j + 1 < list.length ? { tok: list[j + 1], at: j + 1 } : null; }
      if (a.charAt(0) !== '-') return { tok: a, at: j };
      if (a.indexOf('=') >= 0 || BOOL_FLAGS[a]) continue;
      if (vf[a]) { j++; continue; }
      var next = list[j + 1];
      if (next == null || next.charAt(0) === '-') continue;
      return { unknown: a };                 // unknown flag, then a plain word: flag value or package? not guessed
    }
    return null;
  }

  /* One config entry -> {entry, runner, eco, package, pin, fixed, key_names, credential_key_names, read, why} */
  function readEntry(name, spec) {
    var out = { entry: String(name), runner: null, eco: null, package: null, pin: null, fixed: null,
      key_names: [], credential_key_names: [], read: false, why: null };
    function done(kind, why) {
      out.pin = out.pin || pin(out.eco, null, '', kind, why ? { why: why } : null);
      out.package = out.pin.name;
      out.fixed = FIXED[out.pin.kind] ? true : (FLOATING[out.pin.kind] ? false : null);
      out.read = out.pin.kind !== 'UNREAD';
      out.why = out.pin.why || why || null;
      return out;
    }
    if (!spec || typeof spec !== 'object' || Array.isArray(spec)) return done('UNREAD', 'entry is not an object');
    if (spec.args != null && !Array.isArray(spec.args)) return done('UNREAD', '"args" is not a list');
    var args = (spec.args || []);
    if (args.some(function (a) { return typeof a !== 'string'; })) return done('UNREAD', '"args" holds something that is not text');
    var badKeys = ['env', 'environment', 'headers'].filter(function (f) {
      return spec[f] != null && (typeof spec[f] !== 'object' || Array.isArray(spec[f]));
    });
    if (badKeys.length) return done('UNREAD', '"' + badKeys[0] + '" is not an object: its key names were not read');
    var cmdline = str(spec.command).trim();
    if (spec.command != null && typeof spec.command !== 'string') return done('UNREAD', '"command" is not text');
    var wholeCmd = /[\\\/]/.test(cmdline) && /^[a-z]+$/.test(base(cmdline));
    var argv = (cmdline ? [cmdline] : []).concat(args).reduce(function (acc, a, k) {
      if (k === 0 && cmdline && wholeCmd) return acc.concat([a]);
      return acc.concat(/\s/.test(a) && !/^[a-z]+:\/\//i.test(a) ? a.split(/\s+/).filter(Boolean) : [a]);
    }, []);
    if (!argv.length) {
      var hosted = [spec.url, spec.serverUrl, spec.httpUrl, spec.endpoint].some(function (u) { return /^(https?|wss?):\/\//i.test(str(u)); });
      out.key_names = keyNames(spec, argv, null);
      out.credential_key_names = out.key_names.filter(keyLike);
      return hosted ? done('NOT_APPLICABLE', 'hosted address: no version is written in a config')
        : done('UNREAD', 'no command and no address');
    }
    // Find the launcher: the first word, or the first launcher after shell wrappers and VAR=value words.
    var i = 0, wrapped = false, cmd, rest, eco = null;
    function launcherAt(k) {
      var c = base(argv[k]), sub = NPM_SUB[c];
      if (NPX[c]) return { runner: c, eco: 'npm', from: k + 1 };
      if (sub) {
        // "pnpm dlx", "npm exec", "bun x"; flags may sit between the two words
        for (var j = k + 1; j < argv.length; j++) {
          if (sub.indexOf(argv[j]) >= 0) return { runner: c + ' ' + argv[j], eco: 'npm', from: j + 1 };
          if (argv[j].charAt(0) !== '-') break;
        }
        return { runner: c, eco: null, local: true };
      }
      if (c === 'uvx') return { runner: 'uvx', eco: 'pypi', from: k + 1 };
      if (c === 'uv') {
        var t = argv.indexOf('tool', k + 1);
        if (t >= 0 && argv[t + 1] === 'run') return { runner: 'uv tool run', eco: 'pypi', from: t + 2 };
        // "uv run --with NAME program": the program is local, but --with fetches a package by name.
        if (argv.slice(k + 1).some(function (a) { return /^(--with|-w|--with-editable|--with-requirements)(=|$)/.test(a); })) {
          return { runner: 'uv run --with', eco: 'pypi', from: k + 1, withRun: true };
        }
        return { runner: 'uv', eco: null, local: true };
      }
      if (c === 'pipx') return argv[k + 1] === 'run' ? { runner: 'pipx run', eco: 'pypi', from: k + 2 } : { runner: 'pipx', eco: null, local: true };
      if (CONTAINER[c]) {
        if (argv[k + 1] === 'run') return { runner: c + ' run', eco: 'image', from: k + 2 };
        if (argv[k + 1] === 'container' && argv[k + 2] === 'run') return { runner: c + ' run', eco: 'image', from: k + 3 };
        return { runner: c, eco: null, local: true };
      }
      return null;
    }
    var L = null;
    for (; i < argv.length; i++) {
      var c0 = base(argv[i]);
      L = launcherAt(i);
      if (L) break;
      if (WRAP[c0] || /^[A-Za-z_][A-Za-z0-9_]*=/.test(argv[i]) || /^[-\/][A-Za-z]+$/.test(argv[i]) || /^(&&|;|\|\|)$/.test(argv[i])) { wrapped = true; continue; }
      if (wrapped) continue;                 // inside a shell line: keep looking for a launcher
      break;
    }
    out.key_names = keyNames(spec, argv, L ? L.eco : null);
    out.credential_key_names = out.key_names.filter(keyLike);
    if (!L) {
      return wrapped ? done('UNREAD', 'wrapped launch line: no package runner found in it')
        : done('NOT_APPLICABLE', 'runs a local program or script: no version is written in a config');
    }
    out.runner = L.runner;
    if (L.local) return done('NOT_APPLICABLE', 'runs a local project or an existing container');
    eco = out.eco = L.eco;
    rest = argv.slice(L.from);
    cmd = L.runner;
    var named = null, hit, namedCount = 0;
    if (rest.some(function (a) { return /^(&&|\|\||;|\||&)$/.test(a) || /[;|&]$/.test(a) || /^[;|&]/.test(a) || /\$\(|`/.test(a); })) {
      return done('UNREAD', 'the launch line holds more than one command');
    }
    if (L.withRun) {
      var withs = [], other = false;
      rest.forEach(function (a, j) {
        var w = /^(--with|-w)(?:=(.+))?$/.exec(a);
        if (w) withs.push(w[2] || rest[j + 1] || '');
        if (/^(--with-editable|--with-requirements)(=|$)/.test(a)) other = true;
      });
      if (other || withs.length !== 1 || !withs[0] || /,/.test(withs[0])) return done('UNREAD', 'the launch line names more than one package, or a requirements file that was not read');
      if (isGit(withs[0])) { out.eco = 'git'; out.pin = gitPin(withs[0]); return done(); }
      if (/^[a-z]+:\/\//i.test(withs[0]) || isPath(withs[0])) return done('UNREAD', 'the added package is an address or a path, not a named package');
      out.pin = parsePin(withs[0], eco);
      return done();
    }
    if (eco !== 'image') {
      var extra = eco === 'npm' ? /^(-c|--call)(=|$)/ : /^(--with|-w|--with-editable|--with-requirements)(=|$)/;
      if (rest.some(function (a) { return extra.test(a); })) return done('UNREAD', 'the launch line names more than one package or a command string');
      rest.forEach(function (a, j) {
        var m = (eco === 'npm' ? /^(--package|-p)(?:=(.+))?$/ : /^(--from|--spec)(?:=(.+))?$/).exec(a);
        if (m) { namedCount++; if (named == null) named = m[2] || rest[j + 1] || ''; }
      });
      if (namedCount > 1) return done('UNREAD', 'the launch line names more than one package');
    }
    hit = named != null ? { tok: named } : firstPlain(rest, eco);
    if (hit && hit.unknown) return done('UNREAD', 'a flag this check does not know (' + hit.unknown.slice(0, 40) + ') sits before the package or image name');
    if (!hit || !hit.tok) return done('UNREAD', 'no package or image named after ' + cmd);
    if (isGit(hit.tok)) { out.eco = 'git'; out.pin = gitPin(hit.tok); return done(); }
    if (/^[a-z]+:\/\//i.test(hit.tok)) return done('UNREAD', 'launches from an address, not a named package');
    if (isPath(hit.tok)) return done('NOT_APPLICABLE', 'runs a local path');
    out.pin = parsePin(hit.tok, eco);
    return done();
  }

  function off(spec) {
    if (!spec || typeof spec !== 'object') return false;
    return spec.disabled === true || /^true$/i.test(str(spec.disabled)) || spec.enabled === false || /^false$/i.test(str(spec.enabled));
  }
  function serversOf(data) {
    var blocks = data.mcpServers || data.servers || (data.mcp && typeof data.mcp === 'object' ? data.mcp.servers : null);
    if (Array.isArray(blocks)) return blocks.map(function (b, i) { return [b && typeof b.name === 'string' && b.name ? b.name : 'server_' + i, b]; });
    if (blocks && typeof blocks === 'object') return Object.keys(blocks).map(function (k) { return [k, blocks[k]]; });
    return null;
  }

  function syntaxFor(e) {
    if (e.eco === 'npm') return e.package + '@x.y.z';
    if (e.runner === 'uv run --with') return null;   // --with takes a requirement; its exact-pin spelling was not checked at source
    if (e.eco === 'pypi' && /^uv/.test(e.runner)) return e.package + '@x.y.z';
    return null;                              // no example where we have not checked the runner's own documentation
  }
  var WRITTEN = { NONE: 'no version is written after the name', FLOATING_TAG: 'a moving tag is written after the name',
    RANGE: 'a version range is written after the name' };

  /* The one note: a package runner with no fixed version that is also handed a credential-like key. */
  function floatingKeyNote(e, today) {
    if (!e || typeof e !== 'object' || !e.pin || typeof e.pin !== 'object') return null;
    if (e.eco !== 'npm' && e.eco !== 'pypi' && e.eco !== 'git') return null;
    if (typeof e.runner !== 'string' || /^(docker|podman|nerdctl)\b/.test(e.runner)) return null;
    if (!FLOATING[e.pin.kind] || !Array.isArray(e.credential_key_names) || !e.credential_key_names.length || !e.package) return null;
    var keys = e.credential_key_names.slice(0, 5), more = e.credential_key_names.length - keys.length;
    var syn = syntaxFor(e), spec = e.pin.spec ? ' ("' + e.pin.spec.replace(/^@/, '') + '")' : '';
    return {
      code: 'FLOATING_RUNNER_WITH_KEY', level: 'informational', entry: e.entry, package: e.package, eco: e.eco,
      runner: e.runner, pin_kind: e.pin.kind, key_names: e.credential_key_names.slice(), read_on: today,
      text: 'Entry "' + e.entry + '" starts ' + e.package + ' through ' + e.runner + ', and ' + WRITTEN[e.pin.kind] + spec +
        '. An entry like this can pull a newer release when nothing is cached or the cache is refreshed. ' +
        'The same entry is handed ' + keys.join(', ') + (more > 0 ? ' and ' + more + ' more' : '') +
        ' (names only; the values were not read). A release published later would start with that access. ' +
        (syn ? 'Writing an exact version after the name (' + syn + ') fixes which release is requested. ' : 'Writing an exact version fixes which release is requested. ') +
        'That reduces this exposure and does not remove supply-chain risk, and a fixed version also stops receiving fixes. ' +
        'This describes the config text as read on ' + today + '. It is not a statement about the package and not part of any rating.'
    };
  }

  var LIMITS = 'Not read: the values of any key; keys passed as command-line arguments, inside an address or kept in a file; ' +
    'the version actually installed or cached on the machine; any advisory list; whether a tag or range resolves to a release named anywhere. ' +
    'An entry without a note is an entry this check had nothing to say about, not an entry that was checked and passed.';

  /* A whole config -> {read_on, status, complete, entries, notes, not_read, skipped, limits}
     status: 'notes' (at least one note) | 'incomplete' (nothing to say, and something was not read)
             | 'no_note' (every entry was read and none met both halves). Never "clean" or "pass". */
  function assess(data, opts) {
    var today = opts && typeof opts.today === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(opts.today)
      ? opts.today : new Date().toISOString().slice(0, 10);
    var out = { read_on: today, status: 'incomplete', complete: false, entries: [], notes: [], not_read: [], skipped: [], limits: LIMITS };
    if (typeof data === 'string') {
      try { data = JSON.parse(data); } catch (e) { out.not_read.push({ entry: null, why: 'the config is not valid JSON' }); return out; }
    }
    if (!data || typeof data !== 'object' || Array.isArray(data)) { out.not_read.push({ entry: null, why: 'the config is not an object' }); return out; }
    var items = serversOf(data);
    if (!items) { out.not_read.push({ entry: null, why: 'no "mcpServers" or "servers" block found' }); return out; }
    if (!items.length) { out.not_read.push({ entry: null, why: 'the server block is empty' }); return out; }
    items.forEach(function (it) {
      if (off(it[1]) || /^(_|\/\/|#|disabled[-_ ])/i.test(it[0])) { out.skipped.push(it[0]); return; }
      var e = readEntry(it[0], it[1]);
      out.entries.push(e);
      if (!e.read) { out.not_read.push({ entry: e.entry, why: e.why || 'not understood' }); return; }
      var n = floatingKeyNote(e, today);
      if (n) out.notes.push(n);
    });
    if (!out.entries.length) out.not_read.push({ entry: null, why: 'every entry is switched off or parked' });
    out.complete = out.not_read.length === 0;
    out.status = out.notes.length ? 'notes' : (out.complete ? 'no_note' : 'incomplete');
    return out;
  }

  var api = { KINDS: KINDS, parsePin: parsePin, keyLike: keyLike, readEntry: readEntry, floatingKeyNote: floatingKeyNote, assess: assess, LIMITS: LIMITS };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.ConfigPins = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);

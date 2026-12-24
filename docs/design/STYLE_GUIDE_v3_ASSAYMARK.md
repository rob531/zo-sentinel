# AssayMark style guide v3

2026-12-05. Supersedes the brand layer of `STYLE_GUIDE_v2.md` (MCPRisky). Everything in v2 that
is not listed here (type scale, spacing, radius, components, risk scale, honest states) still holds.
Brand source of truth for code: `app/brand/brand.json`. Logo duel with Argon:
`BRAND-ASSAYMARK-R1-20261205` (tower: `D:\zo\runs\brand_assaymark_20261205\`).

## Name
- **AssayMark.** An assay tests metal's purity; the hallmark stamps the result. We promise
  measurement, not safety. An untested server is **Unassayed** (our honest UNKNOWN).
- `ai-assaymark` is only the domain and handle (ai-assaymark.ai/.com/.io). Badges and copy never
  carry the hyphen.
- Scope: agent protocol servers: MCP, A2A, x402, AP2, UCP, AG-UI, ANP.

## Logo
- **Mark:** a chamfered hallmark cartouche holding an assay-strike chevron on a touchstone datum
  line (Argon's concept; replaces Claude's 4-bar draft, which read as a signal meter at 16px).
  32x32 viewBox, 2px round strokes, `currentColor`. Never a shield, lock or signal bars.
- **Unassayed mark:** the same cartouche, dashed and empty. Use it for UNKNOWN/INSUFFICIENT.
- **Wordmark:** `Assay` in `--text` + `Mark` in `--accent`, Inter 600, tracking -0.01em, no glow.
  Markup: `<svg class="am-mark">…</svg>Assay<span>Mark</span>`.
- Files: `app/static/brand/assaymark-mark.svg`, `assaymark-unassayed.svg`, `assaymark-lockup.svg`,
  `favicon.svg` (served at `/static/brand/<file>` and `/favicon.svg`).

## Colour (changes from v2)
| Token | v2 | v3 | Why |
| --- | --- | --- | --- |
| `--accent` | #3DD9F5 cyan | **#9DB8FF touchstone silver-blue** | Cyan was MCPRisky's "cyber" identity. 10.1:1 on `--bg`, 8.9:1 on `--surface-2`. Distinct from every risk colour. |
| `--on-accent` | #06141A | #0A0F1E | Text on the primary button |

Rejected: platinum #C9D4E5 (too close to `--text` and `--risk-unknown`, links read as plain text);
any gold or warm hallmark metal (collides with MEDIUM #FACC15 and HIGH #FB923C).
All other tokens are v2's. Legacy aliases (`--txt`, `--acc`, `--cyan`, `--LOW` …) now point at the
v3 tokens for one release, so un-migrated pages render in the new palette.

## Copy
- Tagline: **"Assayed, not assumed."** Subline: "Every agent endpoint, assayed."
- Badge: `AssayMark: HIGH · model certainty 0.72`. Attribution: `AssayMark · model certainty 0.72`.
  Unknown: `Unassayed: not enough evidence yet` (never N/A, Pending, 0 risk or blank).
- Promise measurement, never safety: assayed, scored, evidence, verdict. Never safe, certified,
  protected, guaranteed, shield, guard. Verdict data labels (TRUSTED_GENERAL …) stay as data.
- Sentence case. No `// ` prefixes. No emoji in headings.
- **The heuristics disclaimer stays, word for word** (Robin, 2026-12-05), widened only in scope to
  every protocol we score. `tests/test_brand_assaymark.py` locks the phrases.

## Enforcement
- `app/brand/brand.json` -> Layer-1 "Brand" section in both directive generators
  (`directive_knowledge_sources.brand_copy_rules`).
- `builder_conventions.json` rule `brand_assaymark_copy` (blocker) and the front-end goose recipe.
- Publisher gate `zo_sentinel/gates/brand.py`: a user-facing build using the retired name is
  refused (`brand_blocked`), evicted and its directive parked, before any PR.
- CI: `tests/test_brand_assaymark.py` on every PR.

## Not yet done
- Hostnames stay mcprisky.io until the domain thread cuts DNS over; then flip
  `canonical_origin` in brand.json and the og:url/og:image tags.
- A new social card image (og:image still points at the 200k robot still).
- Full v2 page sweep (hard-coded px sizes and radii inside each view's inline CSS).

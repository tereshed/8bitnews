#!/usr/bin/env python3
"""story_brief for an episode of a history series, built from the series plan (series/<id>/episodes.yaml).

In the news pipeline the editor writes story_brief after registering the turn in hub. A series episode is not a
news turn: hub doesn't take it and the editor doesn't choose it (countries/es/policy.md, «Исторические серии»).
The brief is built by code from the reviewed plan, as series/gaza/rules.md («Поля контрактов») describes, so the
Research, Script and Legal tasks of a pilot read the same file:

    python3 newsroom/tools/series_brief.py series/gaza 1 > /tmp/story_brief.json

`--check` validates the result against newsroom/contracts/story_brief.schema.json. Exit codes: 0 ok, 2 the plan
or the episode can't be read, 3 the result fails the schema.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = ROOT / "newsroom" / "contracts" / "story_brief.schema.json"

# Sources in the plan carry `kind` reference/perspective/primary; story_brief knows primary/wire/press/other.
KIND = {"primary": "primary"}


class PlanError(Exception):
    pass


def _load_plan(series_dir: Path) -> dict:
    try:
        import yaml
    except ImportError as e:  # pragma: no cover - PyYAML is in every environment that runs the pipeline
        raise PlanError("PyYAML is needed to read the series plan") from e
    path = series_dir / "episodes.yaml"
    try:
        plan = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as e:
        raise PlanError(f"can't read {path}: {e}") from e
    if not isinstance(plan, dict) or not isinstance(plan.get("episodes"), list):
        raise PlanError(f"{path}: no `episodes` list")
    return plan


def _profile(series_dir: Path, channel_id: str) -> dict:
    import yaml

    path = series_dir / "channels" / channel_id / "channel.yaml"
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as e:
        raise PlanError(f"can't read the series profile {path}: {e}") from e


def _covered(ep: dict) -> str:
    chapters = (ep.get("brief") or {}).get("chapters") or []
    titles = [c.get("title", "").strip() for c in chapters if c.get("title")]
    if titles:
        return f"Episode {ep['n']} «{ep['title']}»: " + "; ".join(titles)
    return f"Episode {ep['n']} «{ep['title']}» (epoch {ep['epoch']['from']} to {ep['epoch']['to']})"


def build(series_dir: Path, n: int) -> dict:
    plan = _load_plan(series_dir)
    episodes = {e.get("n"): e for e in plan["episodes"] if isinstance(e, dict)}
    ep = episodes.get(n)
    if ep is None:
        raise PlanError(f"episode {n} is not in the plan (episodes: {sorted(k for k in episodes if k is not None)})")
    brief = ep.get("brief")
    if not isinstance(brief, dict) or not brief.get("development") or not brief.get("sources"):
        raise PlanError(f"episode {n} has no full brief (development and sources) in episodes.yaml")
    channel_id = plan.get("channel_id") or "8bitnews-es"
    profile = _profile(series_dir, channel_id)

    seed = []
    seen = set()
    for s in brief["sources"]:
        url = (s or {}).get("url")
        if not url or url in seen:
            continue
        seen.add(url)
        item = {
            "url": url,
            "outlet": s.get("outlet") or "unknown",
            "published_at": s.get("published_at") or "unknown",
            "kind": KIND.get(s.get("kind"), "other"),
        }
        if s.get("title"):
            item["title"] = s["title"]
        seed.append(item)

    prior = [
        {"release_id": None, "published_at": str(e.get("published") or "unpublished"), "covered": _covered(e)}
        for k, e in sorted(episodes.items())
        if k is not None and k < n
    ]

    title = plan.get("title") or "Gaza, historia de un conflicto"
    return {
        "channel_id": channel_id,
        "country": profile.get("country", "ES"),
        "language": profile.get("language", "es-ES"),
        "story": {
            "title": title,
            "summary": (
                f"«{title}»: a chronological history series of {len(episodes)} episodes on the conflict over "
                "Gaza, from late Ottoman Palestine to the courts and truces after 2023, told neutrally and by "
                "facts, with each side's view attributed (series/gaza/rules.md)."
            ),
            "started_at": str(episodes[min(k for k in episodes if k is not None)]["epoch"]["from"]),
            "hub_story_id": None,
        },
        "development": {
            "summary": f"Episode {n}, «{ep['title']}»: {brief['development']}",
            "reported_at": f"{ep['epoch']['from']}T00:00:00Z",
            "hub_development_id": None,
        },
        "prior_coverage": prior,
        "why_now": f"Episodio {n} de la serie {title}",
        "seed_sources": seed,
        "variant": {"experiment_id": None, "arm_id": f"series-{plan.get('series', 'gaza')}", "params": {}},
    }


def validate(doc: dict) -> list[str]:
    import jsonschema

    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    v = jsonschema.Draft202012Validator(schema)
    return [f"{'/'.join(map(str, e.path)) or '<root>'}: {e.message}" for e in v.iter_errors(doc)]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("series_dir", type=Path, help="series directory, e.g. series/gaza")
    ap.add_argument("episode", type=int)
    ap.add_argument("--check", action="store_true", help="validate against story_brief.schema.json")
    args = ap.parse_args(argv)
    try:
        doc = build(args.series_dir, args.episode)
    except PlanError as e:
        print(f"series_brief: {e}", file=sys.stderr)
        return 2
    if args.check:
        errors = validate(doc)
        if errors:
            print("series_brief: story_brief fails the schema:\n  " + "\n  ".join(errors), file=sys.stderr)
            return 3
    json.dump(doc, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
